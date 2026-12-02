"""Prove quantitative SVG primitives from canonical encodings, never paint color.

Reference guides and card wrappers are not quantitative marks. An unsupported or
ambiguous representation is explicitly unproved; an empty mask is not a pass.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import math
import re

import numpy as np

SHAPES = {'path', 'rect', 'line', 'polyline', 'polygon', 'circle', 'ellipse', 'use'}


def tag(node):
    return node.tag.rsplit('}', 1)[-1]


def primitives(group):
    result = []
    def visit(node):
        if node.get('data-text') is not None or tag(node) in {'text', 'tspan', 'defs', 'style', 'metadata'}:
            return
        if tag(node) in SHAPES:
            result.append(node)
        for child in node:
            visit(child)
    visit(group)
    return result


def field(chart, key):
    value = chart.get('encoding', {}).get(key)
    return value.get('field') if isinstance(value, dict) else value


def numeric_field(chart):
    numeric = {column['name'] for column in chart.get('table', {}).get('columns', [])
               if column.get('type') in {'number', 'integer', 'float', 'numeric'}}
    for key in ('value', 'y', 'x'):
        value = field(chart, key)
        if value in numeric:
            return value
    if len(numeric) == 1:
        return next(iter(numeric))
    raise ValueError('No unambiguous quantitative field in canonical encoding.')


def _number(node, key, default=0.):
    value = float(node.get(key, default))
    if not math.isfinite(value):
        raise ValueError('Nonfinite native chart coordinate.')
    return value


def _axis(values, coordinates):
    """Canonical values must map to one affine axis (including categorical x)."""
    try:
        values = np.asarray(values, dtype=float)
    except (TypeError, ValueError):
        categories = list(dict.fromkeys(values))
        values = np.asarray([categories.index(value) for value in values], dtype=float)
    actual = np.asarray(coordinates, dtype=float)
    if not np.isfinite(values).all() or not np.isfinite(actual).all():
        return False
    if np.ptp(values) == 0:
        return bool(np.ptp(actual) < 1e-6)
    # Centering avoids cancellation with large timestamps / year numbers.
    a, b = values - values.mean(), actual - actual.mean()
    scale = float(np.dot(a, b) / np.dot(a, a))
    return bool(abs(scale) > 1e-12 and np.allclose(b, a * scale, rtol=1e-8, atol=1e-5))


def _point(node):
    return (_number(node, 'cx'), _number(node, 'cy'))


def _edge(a, b):
    return tuple(sorted((tuple(round(x, 5) for x in a), tuple(round(x, 5) for x in b))))


def _legend_rects(shapes, count):
    # A legend is informative too. Keep swatches in the contrast diagnostic.
    nodes = [node for node in shapes if tag(node) == 'rect' and
             _number(node, 'width') > 0 and
             abs(_number(node, 'width') - _number(node, 'height')) < 1e-6]
    return nodes if len(nodes) == count else []


def _bars(shapes, chart, rows):
    values = np.asarray([row[numeric_field(chart)] for row in rows], dtype=float)
    if not np.isfinite(values).all() or not np.any(values):
        raise ValueError('Bar values require finite nonzero quantitative magnitudes.')
    rectangles = [node for node in shapes if tag(node) == 'rect']
    candidates = []
    # A full card is not removed heuristically: it simply cannot satisfy the
    # record-count, common-thickness and canonical-magnitude proof.
    for orientation in ('horizontal', 'vertical'):
        extent, thickness, along, across = (('width', 'height', 'x', 'y') if orientation == 'horizontal'
                                           else ('height', 'width', 'y', 'x'))
        for size in sorted({_number(node, thickness) for node in rectangles}):
            nodes = [node for node in rectangles if abs(_number(node, thickness) - size) < 1e-6]
            if len(nodes) != len(rows) or size <= 0:
                continue
            lengths = np.asarray([_number(node, extent) for node in nodes])
            factor = float(np.dot(np.abs(values), lengths) / np.dot(values, values))
            if factor <= 0 or not np.allclose(lengths, np.abs(values) * factor, rtol=1e-7, atol=1e-6):
                continue
            positions = [_number(node, across) for node in nodes]
            if len(set(round(value, 6) for value in positions)) != len(nodes):
                continue
            # Horizontal positive bars begin at zero; vertical positive bars end
            # there. Negative bars reverse this relation, preserving zero.
            baselines = [_number(node, along) + (_number(node, extent) if
                ((value < 0) == (orientation == 'horizontal')) else 0.)
                for node, value in zip(nodes, values)]
            if np.ptp(baselines) > 1e-5:
                continue
            candidates.append((nodes, orientation))
    if len(candidates) != 1:
        raise ValueError('Canonical bar magnitudes and zero baseline do not identify one mark set.')
    return candidates[0][0], 'canonical_bar_magnitude_and_baseline'


def _points(shapes, chart, rows):
    points = [node for node in shapes if tag(node) == 'circle']
    if len(points) != len(rows) or not points:
        raise ValueError('Canonical rows do not identify one complete point set.')
    xfield, yfield = field(chart, 'x'), field(chart, 'y')
    if not xfield or not yfield:
        raise ValueError('Point charts require canonical x and y encodings.')
    if not _axis([row[xfield] for row in rows], [_number(node, 'cx') for node in points]) or not _axis(
            [row[yfield] for row in rows], [_number(node, 'cy') for node in points]):
        raise ValueError('Native point positions do not preserve canonical affine x/y geometry.')
    selected = list(points)
    series_field = field(chart, 'series')
    series = defaultdict(list)
    for row, node in zip(rows, points):
        series[row.get(series_field) if series_field else None].append((row[xfield], _point(node)))
    if chart.get('chart_type') == 'line':
        expected = Counter()
        for group in series.values():
            try:
                group = sorted(group, key=lambda pair: float(pair[0]))
            except (TypeError, ValueError):
                pass  # Ordered categorical axes retain canonical row order.
            expected.update(_edge(a[1], b[1]) for a, b in zip(group, group[1:]))
        matched = []
        actual = Counter()
        for node in shapes:
            if tag(node) == 'line':
                edge = _edge((_number(node, 'x1'), _number(node, 'y1')),
                             (_number(node, 'x2'), _number(node, 'y2')))
                if edge in expected:
                    actual[edge] += 1
                    matched.append(node)
        if actual != expected:
            raise ValueError('Native line segments do not exactly connect the canonical series points.')
        selected.extend(matched)
    selected.extend(_legend_rects(shapes, len(series)) if series_field else [])
    return selected, 'canonical_affine_points_and_series_connections'


_NUM = r'[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?'
_ARC = re.compile(r'^\s*M\s*(' + _NUM + r')[,\s]+(' + _NUM + r')\s*A\s*(' + _NUM +
    r')[,\s]+(' + _NUM + r')[,\s]+(' + _NUM + r')[,\s]+([01])[,\s]+([01])[,\s]+(' + _NUM + r')[,\s]+(' + _NUM + r')\s*$', re.I)


def _donut(shapes, chart, rows):
    paths = [node for node in shapes if tag(node) == 'path']
    arcs = []
    for node in paths:
        match = _ARC.fullmatch(node.get('d', ''))
        if not match:
            raise ValueError('Unsupported or ambiguous native donut arc geometry.')
        x1, y1, rx, ry, rotation, large, sweep, x2, y2 = map(float, match.groups())
        if rx <= 0 or abs(rx - ry) > 1e-6 or rotation != 0 or sweep != 1:
            raise ValueError('Donut certificate requires circular clockwise arc primitives.')
        arcs.append((np.array([x1, y1]), np.array([x2, y2]), rx, large))
    if len(arcs) < 2:
        raise ValueError('Donut has no complete set of arc primitives.')
    endpoints = np.asarray([arc[0] for arc in arcs])
    if not all(np.allclose(a[1], b[0], atol=2e-4, rtol=0) for a, b in zip(arcs, arcs[1:] + arcs[:1])):
        raise ValueError('Donut arcs do not form a continuous closed ring.')
    if np.linalg.matrix_rank(endpoints[1:] - endpoints[0], tol=1e-5) < 2:
        # Two semicircles have diametrically opposite endpoints.
        center = (arcs[0][0] + arcs[0][1]) / 2
    else:
        center = np.linalg.lstsq(2 * (endpoints[1:] - endpoints[0]),
            np.sum(endpoints[1:] ** 2, axis=1) - np.sum(endpoints[0] ** 2), rcond=None)[0]
    radii = [arc[2] for arc in arcs]
    if np.ptp(radii) > 1e-6 or not np.allclose(np.linalg.norm(endpoints - center, axis=1), radii[0], atol=3e-4, rtol=0):
        raise ValueError('Donut primitives do not share one canonical circle.')
    sweeps = []
    for start, end, radius, large in arcs:
        a, b = start - center, end - center
        angle = math.atan2(float(a[0] * b[1] - a[1] * b[0]), float(np.dot(a, b))) % (2 * math.pi)
        if bool(angle > math.pi + 1e-5) != bool(large):
            raise ValueError('Donut arc flags disagree with its geometry.')
        sweeps.append(angle)
    values = np.asarray([row[numeric_field(chart)] for row in rows], dtype=float)
    if np.any(values <= 0) or not np.isfinite(values).all() or abs(sum(sweeps) - 2 * math.pi) > 1e-4:
        raise ValueError('Donut does not encode a complete positive canonical partition.')
    # Exporters may split a >180-degree category into several arc primitives.
    index = 0
    for wanted in values / values.sum() * 2 * math.pi:
        observed = 0.
        while index < len(sweeps) and observed < wanted - 1e-5:
            observed += sweeps[index]
            index += 1
        if abs(observed - wanted) > 1e-4:
            raise ValueError('Native donut sweep does not preserve canonical category proportions.')
    if index != len(sweeps):
        raise ValueError('Unbound donut arc primitives remain.')
    return paths + _legend_rects(shapes, len(rows)), 'canonical_circular_arc_partition'


def bind_quantitative(group, chart):
    """Return actual Elements and auditable proof; failure never means no marks."""
    shapes = primitives(group)
    try:
        rows = chart.get('table', {}).get('rows', [])
        if not rows:
            raise ValueError('A canonical quantitative chart must contain records.')
        kind = chart.get('chart_type')
        if kind == 'bar':
            nodes, method = _bars(shapes, chart, rows)
        elif kind in {'line', 'scatter'}:
            nodes, method = _points(shapes, chart, rows)
        elif kind == 'donut':
            nodes, method = _donut(shapes, chart, rows)
        else:
            raise ValueError('No quantitative primitive certificate for chart type: ' + str(kind))
        if not nodes:
            raise ValueError('Canonical quantitative marks are absent.')
        return dict(passed=True, nodes=nodes, method=method, records=len(rows),
                    selected_marks=len(nodes), excluded_nondata_primitives=len(shapes) - len(nodes))
    except (KeyError, TypeError, ValueError, np.linalg.LinAlgError) as error:
        return dict(passed=False, nodes=[], method='unproved', records=len(chart.get('table', {}).get('rows', [])),
                    selected_marks=0, reason=str(error))
