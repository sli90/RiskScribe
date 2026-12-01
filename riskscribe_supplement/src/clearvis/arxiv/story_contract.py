"""Check declared story structure and recalculate explicit numeric claims.

These checks establish traceability and sequence completeness, not reader comprehension.
"""
from collections import Counter
import math
import re

ORGANIZATIONS = (
    'regular_columns', 'mixed_sections', 'text_visual_composition',
    'repeated_panels_grid', 'illustration_centered_composition',
)
LEGACY_HEADINGS = {'what is measured', 'what the values show', 'how to use this'}


def evaluate_derivation(expression, charts):
    """Evaluate a small, explicit arithmetic tree; never execute supplied code."""
    op = expression['op']
    if op in {'lookup', 'sum', 'mean', 'min', 'max'}:
        chart = charts[expression['chart_id']]
        filters = expression.get('filter', {})
        fields = {c['name'] for c in chart['table']['columns']}
        if not set(filters) <= fields or expression['field'] not in fields:
            raise ValueError('Numeric assertion references absent table fields')
        rows = [row for row in chart['table']['rows']
                if all(row[key] == value for key, value in filters.items())]
        values = [row[expression['field']] for row in rows]
        if not values or any(type(v) not in (int, float) or not math.isfinite(v) for v in values):
            raise ValueError('Numeric assertion requires finite numeric observations')
        if op == 'lookup':
            if len(values) != 1:
                raise ValueError('A lookup assertion must identify exactly one row')
            value = values[0]
        elif op == 'sum':
            value = math.fsum(values)
        elif op == 'mean':
            value = math.fsum(values) / len(values)
        elif op == 'min':
            value = min(values)
        else:
            value = max(values)
        return value, {chart['id']}
    if op not in {'difference', 'ratio_percent'} or len(expression.get('operands', [])) != 2:
        raise ValueError('Unsupported assertion operation or operand count')
    left, left_ids = evaluate_derivation(expression['operands'][0], charts)
    right, right_ids = evaluate_derivation(expression['operands'][1], charts)
    if op == 'ratio_percent' and right == 0:
        raise ValueError('Percentage change requires a nonzero reference value')
    value = left - right if op == 'difference' else 100 * (left / right - 1)
    if not math.isfinite(value):
        raise ValueError('Arithmetic assertion exceeds the finite supported range')
    return value, left_ids | right_ids


def validate_layout_request(request):
    """Validate automatic policy or an explicit, nonempty category restriction."""
    if not isinstance(request, dict) or set(request) != {'selection_mode', 'allowed_reference_organizations'}:
        raise ValueError('Layout policy requires selection_mode and allowed_reference_organizations')
    mode = request['selection_mode']
    allowed = request['allowed_reference_organizations']
    if mode == 'automatic':
        if allowed is not None:
            raise ValueError('Automatic category selection requires null allowed_reference_organizations')
    elif mode == 'restricted':
        if not isinstance(allowed, list) or not allowed or any(not isinstance(v, str) for v in allowed):
            raise ValueError('Restricted category selection requires a nonempty category list')
        if len(set(allowed)) != len(allowed) or not set(allowed) <= set(ORGANIZATIONS):
            raise ValueError('Restricted categories must be unique supported organizations; unknown is not a category')
    else:
        raise ValueError('Unsupported category selection_mode')
    return {'selection_mode': mode,
            'allowed_reference_organizations': None if allowed is None else sorted(allowed)}


def validate_story_manifest(case, reference_ids):
    items = {item['id']: item for item in case['content']}
    if len(items) != len(case['content']):
        raise ValueError('Duplicate story item IDs')
    design = case['story_design']
    charts = {key: item for key, item in items.items() if item['kind'] == 'chart'}
    texts = [item for item in items.values() if item['kind'] == 'text']
    if design['declared_counts'] != {'charts': len(charts), 'texts': len(texts)}:
        raise ValueError('Declared story counts differ from the actual content')
    sequence = design['reading_sequence']
    if len(sequence) != len(items) or set(sequence) != set(items):
        raise ValueError('Every story item must appear exactly once in the reading sequence')
    if [beat['item_id'] for beat in design['beats']] != sequence:
        raise ValueError('Story beats must follow the declared reading sequence')
    if any(not beat['purpose'].strip() for beat in design['beats']):
        raise ValueError('Every story beat needs an explicit communicative purpose')
    expected_edges = [list(edge) for edge in zip(sequence, sequence[1:])]
    if case['relationships']['reading_order'] != expected_edges:
        raise ValueError('Layout reading-order edges must preserve the complete story sequence')
    if not design['reference_ids'] or not set(design['reference_ids']) <= set(reference_ids):
        raise ValueError('Story design has absent or unknown research references')
    policy = validate_layout_request(case['layout_request'])
    titles = [item['title'].strip() for item in texts]
    normalized = [title.casefold() for title in titles]
    if any(not title for title in titles) or len(set(normalized)) != len(normalized):
        raise ValueError('Story text headings must be nonempty and distinct within a case')
    if set(normalized) & LEGACY_HEADINGS:
        raise ValueError('Repeated legacy generic headings are excluded from this varied benchmark')
    receipts = []
    for claim in case.get('factual_assertions', []):
        item = items[claim['item_id']]
        field = claim['field']
        if item['kind'] != 'text' or field not in {'title', 'text'}:
            raise ValueError('Narrative assertions must bind to a text title or paragraph')
        actual, used = evaluate_derivation(claim['derivation'], charts)
        if type(claim['value']) not in (int, float) or not math.isclose(actual, claim['value'], rel_tol=1e-10, abs_tol=1e-8):
            raise ValueError('Narrative quantity does not match the target table calculation')
        fmt = claim['format_spec']
        if not re.fullmatch(r'(?:,)?(?:\.\d{1,2})?[fg]|d', fmt):
            raise ValueError('Unsupported or unbounded narrative numeric format')
        formatted = format(int(actual) if fmt == 'd' and float(actual).is_integer() else actual, fmt)
        if formatted != claim['formatted_value'] or formatted not in item[field]:
            raise ValueError('Displayed numeric claim does not match its verified formatted value')
        hashes = {key: charts[key]['table_sha256'] for key in used}
        if claim['evidence_table_sha256'] != hashes:
            raise ValueError('Numeric claim evidence hashes do not match the exact tables used')
        sources = {sid for key in used for sid in charts[key]['source_ids']}
        if set(claim['source_ids']) != sources or not sources <= set(item['source_ids']):
            raise ValueError('Numeric claim source attribution is incomplete or incorrect')
        receipts.append({'assertion_id': claim['assertion_id'], 'value': actual,
                         'formatted_value': formatted, 'verified': True})
    if not receipts:
        raise ValueError('Each development story must include traceable numeric evidence')
    return {'case_id': case['case_id'], 'chart_count': len(charts), 'text_count': len(texts),
            'body_box_count': len(items), 'style_id': design['style_id'],
            'style_name': design['style_name'], 'text_titles': titles,
            'reading_sequence': sequence,
            'role_sequence': [items[key]['role'] for key in sequence],
            'layout_request': policy,
            'numeric_assertion_count': len(receipts), 'numeric_assertions': receipts,
            'structural_checks_passed': True}


def audit_collection(cases, reference_ids):
    records = [validate_story_manifest(case, reference_ids) for case in cases]
    if len(records) != 20 or len({r['case_id'] for r in records}) != 20:
        raise ValueError('This frozen development benchmark requires twenty distinct cases')
    combinations = Counter((r['chart_count'], r['text_count']) for r in records)
    styles = Counter(r['style_id'] for r in records)
    selection_modes = Counter(r['layout_request']['selection_mode'] for r in records)
    allowed = Counter(org for r in records
                      for org in (r['layout_request']['allowed_reference_organizations'] or ORGANIZATIONS))
    titles = [t.casefold() for r in records for t in r['text_titles']]
    role_patterns = {tuple(r['role_sequence']) for r in records}
    if len(combinations) < 10 or not {(1, 5), (2, 3)} <= set(combinations):
        raise ValueError('Benchmark must include ten content combinations and both user examples')
    if len(styles) < 8 or len(role_patterns) < 3:
        raise ValueError('Benchmark requires varied story treatments and semantic reading patterns')
    if len(set(titles)) != len(titles):
        raise ValueError('Text headings must be distinct across the twenty stories')
    return {'status': 'PASS', 'case_count': len(records),
            'chart_count': sum(r['chart_count'] for r in records),
            'text_count': len(titles), 'unique_text_title_count': len(set(titles)),
            'content_combination_count': len(combinations),
            'content_combinations': [{'charts': a, 'texts': b, 'cases': n}
                                     for (a, b), n in sorted(combinations.items())],
            'story_style_count': len(styles), 'story_style_counts': dict(sorted(styles.items())),
            'semantic_role_order_count': len(role_patterns),
            'selection_mode_counts': dict(sorted(selection_modes.items())),
            'allowed_category_counts': dict(sorted(allowed.items())),
            'balanced_category_selection_required': False,
            'numeric_assertion_count': sum(r['numeric_assertion_count'] for r in records),
            'scope': 'Declared story structure, automatic/restricted layout policy and arithmetic traceability; no forced category balance or claim of reader comprehension',
            'cases': records}
