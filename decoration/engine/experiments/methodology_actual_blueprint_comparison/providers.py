"""Fresh model artwork from the actual informative SVG blueprint and brief.

All three arms receive the complete native-content blueprint. No abstract
reservation image or additional quiet-box JSON is appended by this adapter.
The preserved original prompt compilers own the creative/reading instructions.
"""
from __future__ import annotations

from copy import deepcopy
import importlib.util
from pathlib import Path
import sys

from PIL import Image, ImageOps

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
_BASE_PATH = HERE.parent / 'methodology_model_comparison/providers_adapter.py'
_SPEC = importlib.util.spec_from_file_location('_actual_blueprint_transport_base', _BASE_PATH)
_BASE = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _BASE
_SPEC.loader.exec_module(_BASE)
CompletedArtworkInvalid = _BASE.CompletedArtworkInvalid


class OriginalBlueprintProviders(_BASE.ProvidersAdapter):
    """Preserve each provider's recorded model and one-dispatch transport."""

    @staticmethod
    def _profile(profile):
        if profile.get('id') not in {'gpt', 'claude', 'gemini'}:
            raise ValueError('Only the three explicitly recorded model arms are allowed.')
        return profile

    def _request(self, folder, request):
        request = deepcopy(request)
        if request.get('schema') == 'riskscribe.methodology.fullpage.v1':
            request.update(guide_semantics=(
                'full_informative_structural_blueprint' if request.get('purpose') == 'route_a_preparation'
                else 'full_informative_expanded_blueprint'),
                controller_declares_native_content_in_guide=True,
                abstract_reservation_guide_used=False,
                extra_quiet_box_json_appended=False)
        if request.get('profile') == 'gemini' and request.get('schema') == 'riskscribe.methodology.local_seam.v1':
            request.update(native_mask_supplied=False, semantic_mask_guidance=True,
                mask_enforcement='Provider prompt approximation; exact original mask is enforced by CPU composition.',
                exact_seam_composite_required=True)
        return super()._request(folder, request)

    def generate_prepared_page(self, profile, blueprint, prompt, native_size, folder,
                               *, attempt=1, allow_paid=False, direction=None, info=None):
        self._profile(profile)
        if isinstance(attempt, bool) or attempt not in (1, 2):
            raise ValueError('Artwork preparation supports at most two semantic candidates.')
        if profile['id'] != 'gemini':
            return super().generate_prepared_page(profile, blueprint, prompt, native_size, folder,
                                                  attempt=attempt, allow_paid=allow_paid)
        return self._gemini_page(profile, blueprint, prompt, native_size, folder,
            purpose='route_a_preparation', attempt=attempt, direction=direction,
            info=info, allow_paid=allow_paid)

    def generate_spread(self, profile, blueprint, prompt, native_size, folder,
                        *, allow_paid=False, direction=None, info=None):
        self._profile(profile)
        if profile['id'] != 'gemini':
            return super().generate_spread(profile, blueprint, prompt, native_size, folder,
                                           allow_paid=allow_paid)
        return self._gemini_page(profile, blueprint, prompt, native_size, folder,
            purpose='route_b_full_spread', attempt=1, direction=direction,
            info=info, allow_paid=allow_paid)

    def _gemini_page(self, profile, blueprint, prompt, native_size, folder, *,
                     purpose, attempt, direction, info, allow_paid):
        blueprint = Path(blueprint).resolve()
        native_size = tuple(map(int, native_size))
        if len(native_size) != 2 or min(native_size) <= 0:
            raise ValueError('A complete positive native canvas is required.')
        if not isinstance(direction, dict) or not direction.get('palette', {}).get('paper_hex'):
            raise ValueError('Gemini artwork requires this model arm\'s grounded direction.')
        if info is not None:
            if not isinstance(info, dict):
                raise ValueError('Optional geometry provenance must be a dictionary.')
            if info.get('native_canvas') and tuple(info['native_canvas']) != native_size:
                raise ValueError('Supplied native geometry differs from the actual blueprint.')
            if info.get('guide_path') and Path(info['guide_path']).resolve() != blueprint:
                raise ValueError('Supplied guide provenance differs from the actual blueprint.')
        prompt = self._prompt(prompt)
        with Image.open(blueprint) as image:
            if image.size != native_size or image.convert('RGBA').getchannel('A').getextrema() != (255, 255):
                raise ValueError('The opaque actual infographic guide must retain the native canvas.')
        # Only the aspect ratio is sent by the preserved Gemini SDK transport;
        # it does not support an arbitrary exact raster size like GPT Image 2.
        mapping = self.p.provider_canvas({'native_canvas': list(native_size)})
        request = {'schema': 'riskscribe.methodology.actual_gemini_fullpage.v1',
            'profile': profile['id'], 'requested_model': profile['art_model'],
            'purpose': purpose, 'semantic_attempt': attempt,
            'blueprint_path': str(blueprint), 'blueprint_sha256': self.p.sha(blueprint),
            'prompt_sha256': _BASE._text_sha(prompt), 'native_size': list(native_size),
            'direction': _BASE._plain(direction), 'geometry_provenance': _BASE._plain(info),
            'image_size': profile.get('image_size', '2K'), 'aspect_ratio': mapping['aspect_ratio'],
            'guide_semantics': ('full_informative_structural_blueprint' if purpose == 'route_a_preparation'
                                else 'full_informative_expanded_blueprint'),
            'controller_declares_native_content_in_guide': True,
            'abstract_reservation_guide_used': False, 'extra_quiet_box_json_appended': False,
            'guide_resized_or_repainted_before_dispatch': False,
            'maximum_prepared_candidates': 2, 'maximum_route_b_full_spreads': 1,
            'style_reference_supplied': False, 'native_mask_supplied': False,
            'transport_retries': 0, 'hidden_code_corrections': 0, 'vlm_reviews': 0,
            'same_provider_only': True,
            'normalization': 'Uniform LANCZOS center-cover to the exact native canvas; no paper matte or cleanup.'}
        folder, fingerprint = self._request(folder, request)
        guide = folder / 'informative_blueprint.png'
        self._immutable_bytes(guide, blueprint.read_bytes())
        self._immutable_bytes(folder / 'source_prompt.txt', prompt.encode('utf-8'))
        saved = self._cached(folder, fingerprint)
        if saved is not None:
            return saved
        if not allow_paid:
            return {'status': 'prepared_no_api_calls', 'request_fingerprint': fingerprint,
                    'request_path': str(folder / 'adapter_request.json'),
                    'native_size': list(native_size), 'image_size': profile.get('image_size', '2K'),
                    'aspect_ratio': mapping['aspect_ratio'], 'new_dispatches': 0}
        self.p.frozen_check()
        # This is the original SDK/ledger implementation. Unlike generate_art,
        # _image_call forwards the exact prompt and PNG bytes with no quiet-box
        # JSON, request-canvas padding, or abstract replacement guide.
        backend = self.p._gemini()
        raw, receipt = backend._image_call(profile, 'image_generation', prompt, [guide],
            folder / 'api', mapping, extra={
                'actual_informative_blueprint_supplied': True,
                'extra_quiet_box_json_appended': False,
                'source_blueprint_sha256': self.p.sha(blueprint),
                'semantic_attempt': attempt, 'purpose': purpose})
        if receipt.get('requested_model') != profile['art_model']:
            raise ValueError('Gemini returned metadata for a different requested model.')
        raw = Path(raw)
        with Image.open(raw) as image:
            returned_size = list(image.size)
            if image.convert('RGBA').getchannel('A').getextrema() != (255, 255):
                self.p.write(folder / 'completed_invalid_artwork.json', {
                    'status': 'completed_nonopaque_artwork', 'api_receipt': receipt,
                    'semantic_attempt_consumed': True, 'local_matte_added': False})
                raise CompletedArtworkInvalid('Gemini returned nonopaque whole-page artwork; no local matte was added.')
            native = folder / 'native_background.png'
            ImageOps.fit(image.convert('RGB'), native_size, method=Image.Resampling.LANCZOS,
                         centering=(.5, .5)).save(native)
        return self._save_result(folder, fingerprint, {
            'status': 'completed', 'profile': 'gemini', 'method': profile['method'],
            'purpose': purpose, 'semantic_attempt': attempt,
            'requested_model': profile['art_model'], 'returned_model': receipt.get('returned_model'),
            'native_background_path': str(native), 'native_background_sha256': self.p.sha(native),
            'artwork_path': str(native), 'artwork_sha256': self.p.sha(native),
            'raw_background_path': str(raw), 'raw_background_sha256': self.p.sha(raw),
            'artwork_svg_path': None, 'renderer': None, 'api_receipt': receipt,
            'native_size': list(native_size), 'returned_size': returned_size,
            'image_size': profile.get('image_size', '2K'), 'aspect_ratio': mapping['aspect_ratio'],
            'model_calls': receipt.get('application_dispatches', 1),
            'new_dispatches': receipt.get('new_dispatches', 1),
            'controller_declares_native_content_in_guide': True,
            'extra_quiet_box_json_appended': False, 'guide_bytes_unchanged': True,
            'hidden_code_corrections': 0, 'vlm_reviews': 0, 'same_provider_only': True,
            'normalization': request['normalization']})
