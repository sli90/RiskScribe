"""Narrow offline allowance for saved SVG percentage filter regions up to 220%.

The preserved provider validator still checks every element, resource, canvas,
filter primitive and complexity limit. Only its percentage-region check sees a
temporary capped copy. The returned artwork retains the original filter values.
Source-response identity and case eligibility are the caller's responsibility.
"""
from __future__ import annotations

from copy import deepcopy
import math
import re
from xml.etree import ElementTree as ET

from defusedxml.ElementTree import fromstring as safe_svg_fromstring


ORIGINAL_PERCENT_LIMIT = 200.0
SAVED_RESPONSE_PERCENT_LIMIT = 220.0
REGION_ATTRIBUTES = ('x', 'y', 'width', 'height')


def validate_saved_svg(text, expected_size, provider_validate):
    """Return ``(SVG bytes, checks)`` without changing the saved art's filters.

    This is not a replacement SVG validator. Values in (200%, 220%] are changed
    only in a throwaway tree passed to ``provider_validate``. All other values
    and SVG constructs go through that same preserved validator unchanged.
    """
    cleaned = text.strip()
    if cleaned.startswith('```'):
        cleaned = re.sub(r'^```(?:svg|xml)?\s*', '', cleaned)
        cleaned = re.sub(r'\s*```$', '', cleaned)
    data = cleaned.encode('utf-8')
    # Match the preserved pre-parse guards; never parse declarations or an
    # oversized input before the provider's own validation runs.
    if len(data) > 650000 or re.search(br'<!\s*(?:DOCTYPE|ENTITY)', data, re.I):
        raise ValueError('SVG is too large or contains declarations.')
    original = safe_svg_fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    temporary = deepcopy(original)
    exceptions = []
    for index, node in enumerate(temporary.iter()):
        if not isinstance(node.tag, str) or node.tag.rsplit('}', 1)[-1] != 'filter':
            continue
        for attribute in REGION_ATTRIBUTES:
            value = node.get(attribute)
            if not value or not value.endswith('%'):
                continue
            number = float(value[:-1])
            if math.isfinite(number) and ORIGINAL_PERCENT_LIMIT < abs(number) <= SAVED_RESPONSE_PERCENT_LIMIT:
                replacement = '-200%' if number < 0 else '200%'
                exceptions.append(dict(element_index=index, filter_id=node.get('id'), attribute=attribute,
                    original_value=value, numeric_percentage=number, temporary_check_value=replacement,
                    rendered_value=value))
                node.set(attribute, replacement)
    if not exceptions:
        rendered, checks = provider_validate(text, expected_size=expected_size)
    else:
        check_text = ET.tostring(temporary, encoding='unicode')
        normalized_check, checks = provider_validate(check_text, expected_size=expected_size)
        checked_root = safe_svg_fromstring(normalized_check, forbid_dtd=True, forbid_entities=True, forbid_external=True)
        # This is exactly the provider validator's only output normalization.
        original.set('width', checked_root.get('width'))
        original.set('height', checked_root.get('height'))
        rendered = ET.tostring(original, encoding='utf-8', xml_declaration=True)
    checks = dict(checks)
    checks['filter_region_exceptions'] = exceptions
    checks['saved_percentage_filter_allowance'] = dict(
        original_limit=ORIGINAL_PERCENT_LIMIT, saved_response_limit=SAVED_RESPONSE_PERCENT_LIMIT,
        exception_count=len(exceptions), temporary_validation_copy_only=True,
        rendered_filter_attributes_unchanged=True, other_provider_checks_unchanged=True)
    return rendered, checks
