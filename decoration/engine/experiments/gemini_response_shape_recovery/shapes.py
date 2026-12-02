"""Strict JSON-envelope recovery without another model invocation.

Only documented outer wrappers are normalized. Schema, exact quote grounding,
palette validation, canonical content, and CPU-owned geometry remain checked by
the preserved validators. Saved requests and raw responses are never replaced.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
RECOVERY = HERE.parent / 'art_brief_recovery'
if str(RECOVERY) not in sys.path:
    sys.path.insert(0, str(RECOVERY))
from briefs import recover_brief
from recovery_provider import verify_completed_direction


class ResponseShapeError(ValueError):
    """The response wrapper is ambiguous or not one of the supported shapes."""


class ContextIdentityError(ValueError):
    """The recovery context is not the same canonical/measured input."""


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf-8')


def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def normalize_art_direction(value):
    """Accept an object, or unwrap exactly one object; never select from many."""
    if isinstance(value, dict):
        return value
    if isinstance(value, list) and len(value) == 1 and isinstance(value[0], dict):
        return value[0]
    raise ResponseShapeError('ArtDirection requires one object or a singleton list containing one object; no entries may be selected or discarded.')


def normalize_batch_brief(value):
    """Preserve every brief while adding only the required ``briefs`` wrapper."""
    if isinstance(value, dict):
        return value
    if isinstance(value, list) and len(value) == 1 and isinstance(value[0], dict) and set(value[0]) == {'briefs'}:
        return value[0]
    if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
        return {'briefs': value}
    raise ResponseShapeError('BatchBrief requires an object or a nonempty list of brief objects; every entry must be preserved and validated downstream.')


def normalize_with_audit(value, expected='art_direction'):
    before = _digest(value)
    if expected == 'art_direction':
        normalized = normalize_art_direction(value)
        operation = 'unchanged_object' if isinstance(value, dict) else 'unwrap_singleton_object'
        count = 1
    elif expected == 'batch_brief':
        normalized = normalize_batch_brief(value)
        operation = ('unchanged_object' if isinstance(value, dict) else
                     'unwrap_singleton_batch_object' if normalized is value[0] else 'wrap_all_briefs')
        count = len(normalized['briefs']) if isinstance(normalized.get('briefs'), list) else None
    else:
        raise ResponseShapeError('Unsupported expected response kind: ' + str(expected))
    if before != _digest(value):
        raise RuntimeError('The raw response changed during envelope normalization.')
    audit = dict(schema='riskscribe.response_envelope_normalization.v1', expected=expected,
        operation=operation, raw_type=type(value).__name__, normalized_type=type(normalized).__name__,
        raw_sha256=before, normalized_sha256=_digest(normalized), entry_count=count,
        raw_response_unchanged=True, entries_discarded=0, inner_values_coerced=False,
        schema_and_grounding_validation_still_required=True, model_calls=0)
    return normalized, audit


def _get(value, path):
    for part in path:
        if not isinstance(value, dict) or part not in value:
            return None, False
        value = value[part]
    return value, True


def _set(value, path, replacement):
    for part in path[:-1]:
        value = value[part]
    value[path[-1]] = replacement


def _blueprint_hash(context):
    values = []
    for path in [('blueprint_sha256',), ('blueprint', 'sha256')]:
        value, exists = _get(context, path)
        if exists:
            if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
                raise ContextIdentityError('Blueprint identity requires a complete lowercase SHA-256 value.')
            values.append(value)
    if not values or len(set(values)) != 1:
        raise ContextIdentityError('Blueprint path aliases require one unchanged declared blueprint SHA-256.')
    return values[0]


def verify_context_identity(sharedp, source_context, new_context):
    """Require full JSON identity, allowing only byte-proven blueprint paths.

    Current saved contexts contain hashes rather than paths and therefore must
    match exactly. The two explicit path locations below accommodate a future
    caller without stripping arbitrary paths or fields from the comparison.
    """
    if not isinstance(source_context, dict) or not isinstance(new_context, dict):
        raise ContextIdentityError('Both canonical contexts must be objects.')
    source, target = deepcopy(source_context), deepcopy(new_context)
    aliases = []
    for location in [('blueprint_path',), ('blueprint', 'path')]:
        old, old_exists = _get(source_context, location)
        new, new_exists = _get(new_context, location)
        if not (old_exists and new_exists) or old == new:
            continue
        if not isinstance(old, str) or not isinstance(new, str):
            raise ContextIdentityError('A blueprint path alias must be a string path.')
        expected = _blueprint_hash(source_context)
        if _blueprint_hash(new_context) != expected:
            raise ContextIdentityError('The declared blueprint identity changed.')
        if not Path(old).is_file() or not Path(new).is_file() or sharedp.sha(old) != expected or sharedp.sha(new) != expected:
            raise ContextIdentityError('Both blueprint path aliases must resolve to the exact declared image bytes.')
        marker = {'verified_blueprint_sha256': expected}
        _set(source, location, marker)
        _set(target, location, marker)
        aliases.append(dict(field='.'.join(location), source_path=old, target_path=new, sha256=expected))
    if _canonical(source) != _canonical(target):
        raise ContextIdentityError('The canonical wording, records, measured layout, budget, or other context fields changed.')
    return dict(passed=True, exact_context_json_equal=_canonical(source_context) == _canonical(new_context),
        source_context_sha256=_digest(source_context), target_context_sha256=_digest(new_context),
        blueprint_path_aliases=aliases, canonical_or_layout_fields_changed=False, model_calls=0)


def _immutable_bytes(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        if path.read_bytes() != value:
            raise ValueError('A derived recovery output already contains different bytes: ' + str(path))
    else:
        with path.open('xb') as stream:
            stream.write(value)


def _immutable_json(path, value):
    _immutable_bytes(path, (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n').encode('utf-8'))


def recover_saved_direction(sharedp, earlier, source_folder, new_folder, new_context):
    """Verify and recover one saved direction into a disjoint output folder.

    The returned object is compatible with the controller's direction result.
    ``model_calls`` and ``new_dispatches`` are zero; ``source_model_calls``
    identifies the one historical call. No client or inference method is used.
    """
    source, target = Path(source_folder).resolve(), Path(new_folder).resolve()
    if source == target or target.is_relative_to(source) or source.is_relative_to(target):
        raise ValueError('Recovered outputs must be disjoint from the original direction evidence.')
    original = getattr(earlier, '_preserved_original_art_direction_module', earlier)
    request = sharedp.read(source / 'adapter_request.json')
    profile_id = request.get('profile')
    profiles = getattr(sharedp, 'PROFILES', {})
    if profile_id not in profiles:
        raise ValueError('The saved response profile must exist in the configured provider map.')
    profile = profiles[profile_id]
    context_audit = verify_context_identity(sharedp, request['context'], new_context)
    verified = verify_completed_direction(profile, request['context'], source, sharedp, original)
    normalized, shape_audit = normalize_with_audit(verified['raw_spec'], 'art_direction')
    recovered = recover_brief(normalized, new_context, original, minimum_contrast=6.)
    direction_path, prompt_path = target / 'art_direction.json', target / 'art_prompt.txt'
    audit_path = target / 'source_link_audit.json'
    audit = dict(schema='riskscribe.saved_direction_shape_recovery.v1', passed=True,
        source_folder=str(source), source_identity=verified['audit'], context_identity=context_audit,
        envelope_normalization=shape_audit, direction_validation=recovered['audit'],
        preserved_source_files=verified['protected_files'], original_api_evidence_overwritten=False,
        original_raw_response_unchanged=True, native_words_numbers_glyphs_or_chart_values_modified=False,
        new_model_calls=0, source_model_calls=1)
    _immutable_json(direction_path, recovered['direction'])
    _immutable_bytes(prompt_path, recovered['prompt'].encode('utf-8'))
    _immutable_json(audit_path, audit)
    result = dict(status='completed', direction=recovered['direction'],
        direction_path=str(direction_path), direction_sha256=sharedp.sha(direction_path),
        prompt_path=str(prompt_path), prompt_sha256=sharedp.sha(prompt_path),
        source_request_fingerprint=verified['request_fingerprint'],
        api_receipt=dict(verified['ledger'], new_dispatches=0, reused=True,
                         response_recovered_without_new_inference=True),
        requested_model=profile['reasoning_model'], returned_model=verified['ledger']['returned_model'],
        new_dispatches=0, model_calls=0, source_model_calls=1,
        source_link_audit_path=str(audit_path), source_link_audit_sha256=sharedp.sha(audit_path),
        direction_recovered_from_saved_response=True, shape_normalization=shape_audit['operation'])
    _immutable_json(target / 'recovery_result.json', result)
    changed = [path for path, digest in verified['protected_files'].items()
               if not Path(path).is_file() or sharedp.sha(path) != digest]
    if changed:
        raise RuntimeError('Original direction evidence changed during recovery: ' + str(changed[:5]))
    return result
