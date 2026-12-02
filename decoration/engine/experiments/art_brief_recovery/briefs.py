"""Recover valid creative briefs without arbitrary prose or color-name vetoes.

Canonical subject grounding, required field types, primary color parsing and
contrast remain enforced. Creative prose length, prose digits, and supplementary
scene-color names are not native content and do not invalidate a brief.

The preserved original prompt compiler and palette normalizer execute with a
fresh globals dictionary. The original module and its frozen source are never
edited or monkey-patched.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import re
from types import FunctionType

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


class GroundedSubject(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    description: str = Field(min_length=1)
    source_phrase_id: str = Field(min_length=1)
    source_quote: str = Field(min_length=1)


class Palette(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    paper_hex: str = Field(pattern=r'^#[0-9a-fA-F]{6}$')
    reading_surface_hex: str = Field(pattern=r'^#[0-9a-fA-F]{6}$')
    ink_hex: str = Field(pattern=r'^#[0-9a-fA-F]{6}$')
    accent_hex: str = Field(pattern=r'^#[0-9a-fA-F]{6}$')
    on_accent_hex: str = Field(pattern=r'^#[0-9a-fA-F]{6}$')
    scene_colors: list[str] = Field(min_length=1)
    color_relationships: str = Field(min_length=1)

    @field_validator('scene_colors')
    @classmethod
    def nonempty_color_descriptions(cls, values):
        if any(not value.strip() for value in values):
            raise ValueError('Supplementary scene-color descriptions must be nonempty strings.')
        return values


class ArtDirection(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    topic: str = Field(min_length=1)
    hero_scene: str = Field(min_length=1)
    subjects: list[GroundedSubject] = Field(min_length=1)
    visual_connections: str = Field(min_length=1)
    approximate_layout_reading_summary: str = Field(min_length=1)
    palette: Palette
    prohibited_claims: list[str] = Field(min_length=1)


class BriefValidationError(ValueError):
    def __init__(self, audit):
        self.audit = audit
        super().__init__('Art brief did not meet its grounding/schema/contrast contract: ' +
                         '; '.join(audit.get('errors', [])))


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'),
                      allow_nan=False).encode('utf-8')


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def _luma(color):
    channels = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4
              for value in channels]
    return sum(value * weight for value, weight in zip(linear, (.2126, .7152, .0722)))


def validate_direction(spec, context):
    """Return an audit; only schema, grounding and primary contrast are vetoes."""
    errors, warnings, matches, contrast = [], [], [], []
    audit = {'schema': 'riskscribe.relaxed_creative_brief.validation.v1',
        'word_limits_enforced': False, 'creative_prose_digits_forbidden': False,
        'supplementary_scene_colors_require_hex': False,
        'subject_count_budget_is_advisory': True,
        'geometry_owned_by_cpu': True, 'native_content_modified': False,
        'semantic_entailment_proven': False, 'aesthetic_success_guaranteed': False}
    try:
        parsed = ArtDirection.model_validate(spec)
    except ValidationError as exc:
        errors.extend(str(row) for row in exc.errors(include_context=False))
        return dict(audit, passed=False, errors=errors, warnings=warnings,
                    source_quote_matches=matches, palette_contrast=contrast)
    phrases = context.get('verified_source_phrases') if isinstance(context, dict) else None
    if not isinstance(phrases, list):
        errors.append('Verified canonical source phrases are required.')
        phrases = []
    source = {row.get('id'): row.get('text') for row in phrases
              if isinstance(row, dict) and isinstance(row.get('text'), str)}
    for index, subject in enumerate(parsed.subjects):
        exact = bool(subject.source_phrase_id in source and subject.source_quote.strip()
                     and subject.source_quote in source[subject.source_phrase_id]
                     and re.search(r'[^\W\d_]', subject.source_quote, re.UNICODE))
        matches.append({'subject_index': index, 'source_phrase_id': subject.source_phrase_id,
                        'exact_quote_match': exact})
        if not exact:
            errors.append(f'Subject {index} does not cite an exact canonical phrase.')
    budget = context.get('maximum_illustration_subjects') if isinstance(context, dict) else None
    if isinstance(budget, int) and len(parsed.subjects) > budget:
        warnings.append('Creative subject count exceeds the advisory density budget.')
    prose = [parsed.topic, parsed.hero_scene, parsed.visual_connections,
             parsed.approximate_layout_reading_summary, parsed.palette.color_relationships]
    prose += [subject.description for subject in parsed.subjects] + list(parsed.prohibited_claims)
    if any(not text.strip() for text in prose):
        errors.append('Required creative fields must contain non-whitespace text.')
    colors = parsed.palette.model_dump(mode='json')
    for ink, paper in [('ink_hex', 'paper_hex'), ('ink_hex', 'reading_surface_hex'),
                       ('on_accent_hex', 'accent_hex')]:
        a, b = _luma(colors[ink]), _luma(colors[paper])
        ratio = (max(a, b) + .05) / (min(a, b) + .05)
        passed = math.isfinite(ratio) and ratio >= 4.5
        contrast.append({'ink_role': ink, 'surface_role': paper, 'ratio': ratio,
                         'minimum': 4.5, 'passed': passed})
        if not passed:
            errors.append('Palette has inadequate intended text contrast: ' + ink + '/' + paper)
    return dict(audit, passed=not errors, errors=errors, warnings=warnings,
                source_quote_matches=matches, palette_contrast=contrast,
                creative_prose_word_counts=[len(text.split()) for text in prose],
                supplementary_scene_color_descriptions=list(parsed.palette.scene_colors))


def _clone_function(function, namespace):
    result = FunctionType(function.__code__, namespace, function.__name__,
                          function.__defaults__, function.__closure__)
    result.__kwdefaults__ = deepcopy(function.__kwdefaults__)
    result.__annotations__ = dict(function.__annotations__)
    return result


def recover_brief(raw_spec, context, earlier_module, *, minimum_contrast=6., fit_failure=None):
    """Normalize a grounded brief and compile the unchanged original art prompt.

    Returns JSON-compatible direction/prompt/audit data. This function performs
    no provider calls and executes no model-proposed geometry. ``fit_failure``
    only activates the original compiler's full-page preparation retry wording.
    """
    if not isinstance(raw_spec, dict) or not isinstance(context, dict):
        raise TypeError('A parsed art-direction object and canonical context are required.')
    before_context = _sha(_canonical(context))
    before_spec = _sha(_canonical(raw_spec))
    source = Path(earlier_module.__file__).resolve()
    before_source = _sha(source.read_bytes())
    original_validator = earlier_module.validate_direction
    original_model = earlier_module.ArtDirection
    try:
        parsed = ArtDirection.model_validate(raw_spec).model_dump(mode='json')
    except ValidationError:
        raise BriefValidationError(validate_direction(raw_spec, context)) from None
    # Raw contrast may be repaired by the original hue-preserving normalizer.
    raw_audit = validate_direction(parsed, context)
    fatal_raw = [error for error in raw_audit['errors']
                 if not error.startswith('Palette has inadequate intended text contrast:')]
    if fatal_raw:
        raise BriefValidationError(dict(raw_audit, errors=fatal_raw, passed=False))
    namespace = dict(earlier_module.__dict__)
    namespace.update(validate_direction=validate_direction, ArtDirection=ArtDirection, Palette=Palette)
    normalize = _clone_function(earlier_module.normalize_palette, namespace)
    compile_prompt = _clone_function(earlier_module.compile_prompt, namespace)
    normalized, normalization = normalize(parsed, minimum_contrast=minimum_contrast)
    final_audit = validate_direction(normalized, context)
    if not normalization.get('passed') or not final_audit['passed']:
        raise BriefValidationError(final_audit)
    prompt = compile_prompt(normalized, context, fit_failure=fit_failure)
    unchanged = (before_context == _sha(_canonical(context))
                 and before_spec == _sha(_canonical(raw_spec))
                 and before_source == _sha(source.read_bytes())
                 and earlier_module.validate_direction is original_validator
                 and earlier_module.ArtDirection is original_model)
    if not unchanged:
        raise RuntimeError('The frozen source, canonical context, or raw model brief changed during recovery.')
    audit = {'schema': 'riskscribe.relaxed_creative_brief.recovery.v1',
        'passed': True, 'raw_validation': raw_audit, 'normalized_validation': final_audit,
        'palette_normalization': normalization, 'minimum_normalized_accent_contrast': minimum_contrast,
        'original_compiler_source': str(source), 'original_compiler_source_sha256': before_source,
        'raw_spec_sha256': before_spec, 'context_sha256': before_context,
        'normalized_spec_sha256': _sha(_canonical(normalized)), 'compiled_prompt_sha256': _sha(prompt.encode('utf-8')),
        'original_module_globals_unchanged': True, 'original_source_bytes_unchanged': True,
        'canonical_context_unchanged': True, 'raw_model_brief_unchanged': True,
        'original_artwork_prompt_template_reused': True,
        'model_calls': 0, 'geometry_owned_by_cpu': True,
        'native_words_numbers_glyphs_and_chart_data_modified': False}
    return {'direction': normalized, 'prompt': prompt, 'audit': audit}
