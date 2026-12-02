"""Document-grounded contract for comparing the Section 6 decoration method.

This module distinguishes the method stated in the unchanged Word document,
the preserved implementation, and historical artwork preparation. It imports
no model client, reads no credentials, and performs no calls on import.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parents[1]
WORKSPACE = PIPELINE.parent
DOCUMENT = WORKSPACE / 'assets/authority/RiskScribe_Methodology_revised.docx'
DOCUMENT_SHA256 = '41e3255e433787717881de7695951bc3e25be5e23822266b14894b0066b8a94e'
UNIFIED = HERE.parent / 'unified_editorial_pipeline'
POLICY_SHA256 = '523891a48ec220da7ad50ee12a238d3519bcd5955161a5afbfc021e721c15562'

PAPER_CONTRACT = {
    'schema': 'riskscribe.methodology.section6_contract.v1',
    'authority': {'document': DOCUMENT.name, 'sha256': DOCUMENT_SHA256,
                  'manuscript_bundled': False,
                  'sections': ['6.1', '6.2', '6.3', '6.4', 'Appendix C.1', 'Appendix C.2', 'Appendix C.3'],
                  'preserved_implementation_policy': str(UNIFIED / 'policy.json')},
    'configuration_field_origins': {
        'routing_thresholds': 'document_Appendix_C1_and_preserved_implementation',
        'route_a_one_seam_for_one_or_two_unresolved': 'document_Appendix_C2_and_preserved_implementation',
        'route_a_font_floor_relaxation_0_15': 'preserved_implementation_policy_not_numeric_document_statement',
        'no_second_paid_repair_or_full_page_after_seam': 'document_Appendix_C2_and_preserved_implementation',
        'route_b_expansion_and_ink_halo_transition': 'document_Appendix_C2_and_preserved_implementation',
        'blocking_vlm_reviews_zero': 'preserved_implementation_policy_document_separates_artistic_evaluation',
        'contrast_targets_eligible_fractions_alpha_cutoffs': 'document_Appendix_C3',
        'fresh_route_a_preparation_budget': 'unspecified_in_document_must_be_separately_recorded'},
    'canonical_content': {'exact_words': True, 'chart_records': True, 'native_glyphs': True,
                          'image_model_redraws_native_information': False},
    'routing': {'input': 'full-canvas union of structural boxes, largest empty rectangle, chart count',
                'single_chart_exception': {'maximum_chart_count': 1, 'occupancy_strictly_below': .72},
                'route_b': {'occupancy_at_least': .68, 'multichart_count_at_least': 2,
                            'multichart_empty_fraction_strictly_below': .11},
                'precedence': ['single_chart_exception_A', 'B', 'otherwise_A'],
                'llm_decides_route': False, 'per_case_override': False},
    'route_a': {'canvas': 'original', 'input_artwork': 'prepared_paintings',
                'detect_calm_windows_near_anchors': True, 'joint_native_fit': True,
                'font_floor_relaxation': .15,
                'uniform_component_scaling': True, 'exact_word_rewrap': True,
                'horizontal_bar_common_plot_width_factor_supported': True,
                'approved_composition_reuse': 'only exact input identity and verified approval',
                'cached_painting_reuse_still_requires_fit': True,
                'raw_unresolved_permitted_for_seam': [1, 2],
                'joint_rescue_unresolved_permitted_for_seam': [1, 2],
                'larger_unresolved_action': 'escalate_to_B_before_any_seam_dispatch',
                'maximum_seam_dispatches': 1, 'full_page_generation_after_seam': 0,
                'second_paid_repair_after_seam': 0},
    'route_b': {'plan_before_painting': True, 'height_expansion': .32,
                'side_width_expansion': .30, 'side_supported_but_unexercised_in_document_examples': True,
                'transform': 'translation_only', 'component_scale': 1,
                'retain_line_breaks': True, 'retain_intrinsic_chart_geometry': True,
                'protected_clearance_pixels': 28, 'scenic_transition_pixels': 36,
                'guide_is_visual_not_hard_alpha_guarantee': True,
                'maximum_full_spread_dispatches': 1, 'full_page_retries': 0},
    'composition': {'native_foreground_bypasses_image_model': True,
                    'palette_and_legend_synchronization': True,
                    'local_paper_toned_wash_allowed': True},
    'diagnostics': {'canonical': True, 'chromium_geometry': True, 'pixel_contrast': True,
                    'text_required_ratio': 4.5, 'mark_required_ratio': 3.,
                    'required_eligible_fraction': .99, 'text_alpha_minimum': 245,
                    'mark_alpha_minimum': 230, 'passive': True,
                    'withhold_export_for_diagnostic_failure': False,
                    'prototype_claims_complete_accessibility_conformance': False,
                    'blocking_vlm_reviews': 0, 'aesthetic_approval_is_separate_evaluation': True},
    'documented_models': {'art_direction': 'gpt-5.4-2026-03-05', 'artwork': 'gpt-image-2',
                          'artwork_quality': 'high',
                          'other_comparison_model_configurations_require_separate_record': True},
    'route_a_artwork_preparation': {
        'specified_in_document': False,
        'document_starts_from_prepared_artwork': True,
        'fresh_preparation_budget_requires_explicit_comparison_record': True,
        'two_full_page_attempts_are_not_a_paper_stated_seam_budget': True},
}


def paper_contract():
    """Return fresh data so a caller cannot mutate the shared authority."""
    return deepcopy(PAPER_CONTRACT)


def route(occupied_ratio, empty_fraction, chart_count):
    """Exact C.1 decision order, including strict/equality boundaries."""
    if not 0 <= occupied_ratio <= 1 or not 0 <= empty_fraction <= 1:
        raise ValueError('Normalized routing fractions must be between zero and one.')
    if not isinstance(chart_count, int) or isinstance(chart_count, bool) or chart_count < 0:
        raise ValueError('Chart count must be a nonnegative integer.')
    if chart_count <= 1 and occupied_ratio < .72:
        return 'A'
    if occupied_ratio >= .68 or (chart_count >= 2 and empty_fraction < .11):
        return 'B'
    return 'A'


def route_a_action(raw_unresolved_count, *, joint_unresolved_count=None, seam_already_dispatched=False):
    """Escalate only before the sole seam; afterwards only local CPU recovery."""
    counts = [raw_unresolved_count]
    if joint_unresolved_count is not None:
        counts.append(joint_unresolved_count)
    if any(not isinstance(v, int) or isinstance(v, bool) or v < 0 for v in counts):
        raise ValueError('Unresolved counts must be nonnegative integers.')
    if seam_already_dispatched:
        return 'local_cpu_export_only'
    if raw_unresolved_count == 0:
        return 'native_cpu_export'
    if max(counts) >= 3:
        return 'escalate_to_B_before_dispatch'
    return 'single_seam_rescue'


def historical_preparation_evidence():
    """Recorded old case 19 generation history, not new normative policy."""
    old = PIPELINE / 'outputs/automatic_20_cases_20261125_run03/cases/case_19'
    return {'basis': 'historical_example_not_specified_in_Section6',
            'case_id': 'case_19', 'completed_semantic_full_page_calls': 2,
            'preferred_painting_attempt': 2,
            'original_run_exported_case': False,
            'original_generation_fit_floor_relaxation': .10,
            'later_cpu_calibration_floor_relaxation': .15,
            'later_cpu_calibration_image_calls': 0,
            'painting_required_seam_edit': False,
            'guide_kind': 'informative_structural_blueprint',
            'request_record': str(old / 'artwork/image_request_attempt_02.json'),
            'prompt_record': str(old / 'art_direction/art_prompt_retry.txt'),
            'image_model': 'gpt-image-2', 'quality': 'high', 'requested_size': [1344, 1008],
            'native_canvas': [1600, 1200],
            'painting_sha256': '89cf5610d27d95723713caea740b302833a62168217db61af3d9880e96ecadc0',
            'exact_transport_HTTP_count_known': False}


def comparison_setup(*, preparation, profiles):
    """Require the evaluation setup to expose all preparation assumptions.

This intentionally does not choose a budget or guide for the caller. Those
values must be frozen and described separately from Section 6's prepared-art
Route A. Each model must prepare its own painting, not inherit another arm's
successful OpenAI composition.
"""
    required = {'basis', 'maximum_full_page_candidates', 'conditional_second_candidate',
                'guide_kind', 'resolution_rule', 'selection_rule',
                'preparation_is_separate_from_route_a_seam_budget'}
    if not isinstance(preparation, dict) or required - set(preparation):
        raise ValueError('Explicit artwork-preparation comparison configuration is required.')
    if preparation['basis'] not in {'historical_preparation_control', 'explicit_comparison_setup'}:
        raise ValueError('Do not attribute an unspecified preparation budget to the paper.')
    if preparation['preparation_is_separate_from_route_a_seam_budget'] is not True:
        raise ValueError('Full-page preparation and post-fit seam recovery must remain separate.')
    if not isinstance(preparation['maximum_full_page_candidates'], int) or preparation['maximum_full_page_candidates'] < 1:
        raise ValueError('An explicit positive preparation candidate limit is required.')
    if not profiles or len({p['id'] for p in profiles}) != len(profiles):
        raise ValueError('Comparison model profiles must be unique.')
    for profile in profiles:
        if not all(profile.get(key) for key in ('id', 'direction_model', 'art_model', 'art_medium')):
            raise ValueError('Each model role and artwork medium must be recorded.')
        if profile.get('uses_other_profile_artwork'):
            raise ValueError('A model comparison arm cannot reuse another profile artwork.')
    return {'schema': 'riskscribe.methodology.model_comparison_setup.v1',
            'method_contract': paper_contract(), 'artwork_preparation': deepcopy(preparation),
            'profiles': deepcopy(profiles), 'prepared_artwork_cache_is_profile_specific': True,
            'shared_canonical_inputs_and_route_controller': True,
            'guide_and_written_geometry_must_be_consistent': True,
            'guide_consistency_is_implementation_check_not_new_document_rule': True,
            'no_aesthetic_review_controls_execution': True,
            'model_configuration_is_evaluation_setup_not_retroactive_method_change': True}


def validate_execution(record):
    """Reject the later retry-then-seam controller as a paper-method replay."""
    errors = []
    for key in ('diagnostics_passive', 'always_export_native_content', 'native_content_policy_locked'):
        if record.get(key) is not True:
            errors.append(key)
    if record.get('blocking_vlm_reviews', 0) != 0:
        errors.append('blocking_vlm_reviews')
    if record.get('seam_dispatches', 0) > 1:
        errors.append('seam_budget')
    if record.get('full_page_dispatches_after_seam', 0) != 0:
        errors.append('full_page_after_seam')
    if record.get('route_a_postfit_full_page_retries', 0) != 0:
        errors.append('later_fullpage_retry_controller')
    if record.get('seam_dispatches', 0):
        if record.get('raw_unresolved_at_seam') not in (1, 2):
            errors.append('raw_unresolved_seam_limit')
        if record.get('joint_unresolved_at_seam') not in (1, 2):
            errors.append('joint_unresolved_seam_limit')
    if record.get('final_route') == 'B':
        if record.get('route_b_full_spread_dispatches', 0) > 1:
            errors.append('route_b_generation_budget')
        if record.get('route_b_full_page_retries', 0) != 0:
            errors.append('route_b_retry_budget')
        if record.get('seam_dispatches', 0):
            errors.append('route_b_after_seam')
        if record.get('route_b_translation_only') is not True:
            errors.append('route_b_translation_only')
    if errors:
        raise ValueError('Execution differs from the documented method: ' + ', '.join(errors))
    return {'passed': True, 'checked_contract': PAPER_CONTRACT['schema'], 'errors': [],
            'scope': 'Dispatch and transformation policy; measured final preservation, geometry and contrast remain separate passive diagnostics.'}


def verify_authority():
    """Verify the exact evaluated policy and, if supplied locally, the manuscript."""
    document_hash = hashlib.sha256(DOCUMENT.read_bytes()).hexdigest() if DOCUMENT.is_file() else None
    if document_hash is not None and document_hash != DOCUMENT_SHA256:
        raise ValueError('The methodology document changed; re-audit the authority before running.')
    policy_bytes = (UNIFIED / 'policy.json').read_bytes()
    policy_hash = hashlib.sha256(policy_bytes).hexdigest()
    if policy_hash != POLICY_SHA256:
        raise ValueError('The packaged policy differs from the evaluated policy bytes.')
    policy = json.loads(policy_bytes)
    checks = {'font_floor_relaxation': policy['route_a']['font_floor_relaxation'] == .15,
              'maximum_unresolved_for_seam': policy['route_a']['maximum_unresolved_for_seam'] == 2,
              'maximum_masked_jobs': policy['route_a']['maximum_masked_jobs'] == 1,
              'height_expansion': policy['route_b']['height_expansion'] == .32,
              'side_width_expansion': policy['route_b']['side_width_expansion'] == .30,
              'protected_clearance_pixels': policy['route_b']['protected_clearance_pixels'] == 28,
              'main_scene_fade_pixels': policy['route_b']['main_scene_fade_pixels'] == 36,
              'maximum_route_b_image_jobs': policy['route_b']['maximum_image_jobs'] == 1,
              'blocking_vlm_reviews': policy['blocking_vlm_reviews'] == 0,
              'diagnostics_passive': policy['validation']['diagnostics_passive'] is True,
              'export_withholding': policy['validation']['export_withholding'] is False}
    if not all(checks.values()):
        raise ValueError('The preserved policy differs from the document-grounded contract: ' + str(checks))
    return {'passed': True, 'document_sha256': document_hash,
            'reference_document_sha256': DOCUMENT_SHA256, 'document_verified': document_hash is not None,
            'policy_sha256': policy_hash, 'checks': checks,
            'model_calls': 0, 'verification_writes': 0}
