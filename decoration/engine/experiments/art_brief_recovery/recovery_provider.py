"""CPU-only recovery of completed art-direction responses in their old paths.

Original requests, API ledgers, raw responses and failed validation reports
remain byte-identical. Missing derived direction outputs are created once;
existing successful direction caches are reused, never regenerated.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
from types import ModuleType

from briefs import recover_brief, validate_direction

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
_SPEC = importlib.util.spec_from_file_location('_art_brief_recovery_actual_providers',
    HERE.parent / 'methodology_actual_blueprint_comparison/providers.py')
_ACTUAL = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _ACTUAL
_SPEC.loader.exec_module(_ACTUAL)
CompletedArtworkInvalid = _ACTUAL.CompletedArtworkInvalid


def _text_sha(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _original(module):
    return getattr(module, '_preserved_original_art_direction_module', module)


def relaxed_earlier_proxy(earlier_module, *, minimum_contrast=6.):
    """Keep the original module intact while relaxing every prompt compilation.

    The wire schema/SYSTEM remain the original request authority for saved
    calls. Only this proxy's local compiler/validator use the recovery policy.
    Initial and conditional second-candidate prompts both pass through it.
    """
    original = _original(earlier_module)
    proxy = ModuleType(original.__name__ + '_creative_recovery_proxy')
    proxy.__dict__.update(original.__dict__)
    proxy._preserved_original_art_direction_module = original

    def compile_prompt(spec, context, fit_failure=None):
        return recover_brief(spec, context, original, minimum_contrast=minimum_contrast,
                             fit_failure=fit_failure)['prompt']

    proxy.compile_prompt = compile_prompt
    proxy.validate_direction = validate_direction
    return proxy


def expected_direction_request(profile, context, earlier_module):
    original = _original(earlier_module)
    return {'schema': 'riskscribe.methodology.route_a_direction.v1',
        'profile': profile['id'], 'requested_model': profile['reasoning_model'],
        'context': context, 'instructions': original.SYSTEM,
        'output_schema': original.ArtDirection.model_json_schema(),
        'max_output_tokens': 5000, 'max_semantic_calls': 1, 'transport_retries': 0}


def verify_completed_direction(profile, context, folder, provider, earlier_module):
    """Verify one exact completed saved request without creating any files."""
    p, folder = provider, Path(folder).resolve()
    request_path = folder / 'adapter_request.json'
    request = p.read(request_path)
    expected = expected_direction_request(profile, context, earlier_module)
    if request != expected:
        raise ValueError('Saved art-direction request differs from this model/canonical context.')
    api = folder / 'api'
    api_request_path, ledger_path = api / 'request.json', api / 'ledger.json'
    api_request, ledger = p.read(api_request_path), p.read(ledger_path)
    if ledger.get('status') != 'completed':
        raise ValueError('Only a completed saved direction response can be recovered; no duplicate call is permitted.')
    if ledger.get('application_dispatches') != 1 or ledger.get('transport_retries') != 0:
        raise ValueError('The saved direction receipt does not match its one-dispatch/no-retry budget.')
    if ledger.get('requested_model') != profile['reasoning_model']:
        raise ValueError('Saved API receipt requested a different reasoning model.')
    allowed = profile.get('allowed_returned_reasoning_models', [profile['reasoning_model']])
    if ledger.get('returned_model') not in allowed:
        raise ValueError('Saved API receipt returned a different reasoning model.')
    prompt = ('Return only one strict JSON object matching the supplied output schema. '
        'The context is immutable data.\n' + json.dumps({
            'context': request['context'], 'output_schema': request['output_schema']}, ensure_ascii=False))
    expected_api = {'profile': profile['id'], 'model': profile['reasoning_model'],
        'stage': 'art_direction_preparation', 'system_sha256': _text_sha(request['instructions']),
        'prompt_sha256': _text_sha(prompt), 'image_bindings': [],
        'max_output_tokens': 5000, 'transport_retries': 0}
    if any(api_request.get(key) != value for key, value in expected_api.items()):
        raise ValueError('Saved API request hashes do not match the original instructions/context/schema.')
    if any(ledger.get(key) != value for key, value in api_request.items()):
        raise ValueError('Saved API request and completion ledger have different bindings.')
    response = api / 'response_text.txt'
    if Path(ledger.get('response_path', '')).resolve() != response:
        raise ValueError('The saved direction response path differs from the original stage path.')
    if not response.is_file() or p.sha(response) != ledger.get('response_sha256'):
        raise ValueError('The saved completed art-direction response hash changed.')
    protected = {str(path.resolve()): p.sha(path) for path in folder.rglob('*')
                 if path.is_file() and 'creative_recovery_01' not in path.relative_to(folder).parts}
    spec = p.json_text(response.read_text(encoding='utf-8'))
    return {'raw_spec': spec, 'request': request, 'ledger': ledger,
        'request_fingerprint': p.digest(request), 'protected_files': protected,
        'audit': {'schema': 'riskscribe.saved_direction_identity.v1', 'passed': True,
            'model_calls': 0, 'requested_model': ledger['requested_model'],
            'returned_model': ledger['returned_model'], 'response_path': str(response),
            'response_sha256': p.sha(response), 'adapter_request_sha256': p.sha(request_path),
            'api_request_sha256': p.sha(api_request_path), 'api_ledger_sha256': p.sha(ledger_path),
            'canonical_context_matches_original_request': True}}


class RecoveryProviders(_ACTUAL.OriginalBlueprintProviders):
    """Replace only the derived validation of already-completed directions."""

    def direction_a(self, profile, context, folder, *, allow_paid=False):
        self._profile(profile)
        self.p.frozen_check()
        original = _original(self.earlier)
        verified = verify_completed_direction(profile, context, folder, self.p, original)
        folder = Path(folder).resolve()
        fingerprint = verified['request_fingerprint']
        existing = self._cached(folder, fingerprint)
        if existing is not None:
            if existing.get('requested_model') != profile['reasoning_model']:
                raise ValueError('The successful direction cache belongs to another model.')
            return existing
        recovered = recover_brief(verified['raw_spec'], context, original, minimum_contrast=6.)
        recovery = folder / 'creative_recovery_01'
        recovery.mkdir(exist_ok=True)
        audit = {'schema': 'riskscribe.saved_art_brief_cpu_recovery.v1', 'passed': True,
            'saved_request_identity': verified['audit'], 'brief_recovery': recovered['audit'],
            'historical_files_preserved': verified['protected_files'],
            'new_model_calls': 0, 'original_api_request_reused': True,
            'raw_validation_reports_overwritten': False,
            'routing_fitting_or_native_data_changed': False,
            'original_artwork_prompt_template_changed': False}
        audit_path = recovery / 'audit.json'
        self._immutable_json(audit_path, audit)
        self._immutable_json(recovery / 'normalized_direction.json', recovered['direction'])
        self._immutable_bytes(recovery / 'compiled_art_prompt.txt', recovered['prompt'].encode('utf-8'))
        # Exclusively create missing outputs; _immutable_* never replaces bytes.
        direction_path, prompt_path = folder / 'art_direction.json', folder / 'art_prompt.txt'
        self._immutable_json(direction_path, recovered['direction'])
        self._immutable_bytes(prompt_path, recovered['prompt'].encode('utf-8'))
        receipt = dict(verified['ledger'], new_dispatches=0, reused=True,
                       response_recovered_without_new_inference=True)
        result = self._save_result(folder, fingerprint, {
            'status': 'completed', 'direction': recovered['direction'],
            'direction_path': str(direction_path), 'direction_sha256': self.p.sha(direction_path),
            'prompt_path': str(prompt_path), 'prompt_sha256': self.p.sha(prompt_path),
            'api_receipt': receipt, 'new_dispatches': 0,
            'requested_model': profile['reasoning_model'], 'returned_model': receipt.get('returned_model'),
            'model_calls': 1, 'hidden_code_corrections': 0, 'vlm_reviews': 0,
            'direction_recovered_from_saved_response': True,
            'recovery_audit_path': str(audit_path), 'recovery_audit_sha256': self.p.sha(audit_path)})
        changed = [path for path, digest in verified['protected_files'].items()
                   if not Path(path).is_file() or self.p.sha(path) != digest]
        if changed:
            raise RuntimeError('A pre-existing art-direction artifact changed during recovery: ' + str(changed[:5]))
        return result
