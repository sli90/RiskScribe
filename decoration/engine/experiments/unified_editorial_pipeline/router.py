"""Dependency-free, exact geometric routing before any model dispatch.

Content occupancy uses the canonical structural layout boxes, not ink pixels.
The largest open window is the exact largest empty axis-aligned rectangle:
its left/right boundaries necessarily lie on the canvas or an obstacle edge.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import time

ROUTE_A = 'immersive_in_place'
ROUTE_B = 'expanded_editorial_spread'


def _clip(box, width, height):
    x, y, w, h = map(float, box)
    left, top = max(0., x), max(0., y)
    right, bottom = min(float(width), x+w), min(float(height), y+h)
    return [left, top, max(0., right-left), max(0., bottom-top)]


def _union_intervals(intervals):
    merged = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(end, merged[-1][1])
        else:
            merged.append([start, end])
    return merged


def union_area(boxes, width, height):
    boxes = [_clip(b, width, height) for b in boxes]
    edges = sorted({0., float(width), *(x for x,y,w,h in boxes), *(x+w for x,y,w,h in boxes)})
    area = 0.
    for left, right in zip(edges, edges[1:]):
        covered = _union_intervals([(y, y+h) for x,y,w,h in boxes if x < right and x+w > left])
        area += (right-left)*sum(b-a for a,b in covered)
    return area


def largest_empty_rectangle(boxes, width, height):
    boxes = [_clip(b, width, height) for b in boxes]
    boxes = [b for b in boxes if b[2] > 0 and b[3] > 0]
    edges = sorted({0., float(width), *(x for x,y,w,h in boxes), *(x+w for x,y,w,h in boxes)})
    best, best_area = [0.,0.,0.,0.], 0.
    for i, left in enumerate(edges[:-1]):
        for right in edges[i+1:]:
            intervals = _union_intervals([(y,y+h) for x,y,w,h in boxes if x < right and x+w > left])
            cursor = 0.
            for top,bottom in intervals + [[float(height), float(height)]]:
                candidate = [left,cursor,right-left,top-cursor]
                area = candidate[2]*candidate[3]
                if area > best_area:
                    best,best_area = candidate,area
                cursor = max(cursor,bottom)
    return best,best_area


def route_metrics(width, height, boxes, chart_count):
    started = time.perf_counter()
    width,height = int(width),int(height)
    if width <= 0 or height <= 0:
        raise ValueError('A positive canonical canvas is required.')
    area = width*height
    occupied = union_area(boxes,width,height)
    rectangle,window_area = largest_empty_rectangle(boxes,width,height)
    ratio,window = occupied/area,window_area/area
    a_formula = (window >= .11 and ratio < .68) or (chart_count <= 1 and ratio < .72)
    b_formula = ratio >= .68 or (window < .11 and chart_count >= 2)
    # The explicitly stated single-chart exception is the more specific rule.
    if chart_count <= 1 and ratio < .72:
        route,reason = ROUTE_A,'single_chart_exception'
    elif b_formula:
        route,reason = ROUTE_B,'dense_or_no_multichart_scenic_window'
    else:
        route,reason = ROUTE_A,('open_scenic_window' if a_formula else 'uncovered_formula_defaults_to_in_place')
    return dict(width=width,height=height,canvas_area=area,occupied_area=occupied,
        occupied_ratio=ratio,largest_open_window_box=rectangle,
        largest_open_window_area=window_area,largest_open_window_ratio=window,
        chart_count=int(chart_count),aspect_ratio=width/height,route=route,route_reason=reason,
        route_a_formula=bool(a_formula),route_b_formula=bool(b_formula),
        formula_overlap=bool(a_formula and b_formula),
        deterministic_precedence='single-chart A exception, then B, otherwise A',
        elapsed_seconds=time.perf_counter()-started,api_calls=0)


def inspect_prepared(prepared_dir, case_id=None):
    started = time.perf_counter()
    prepared_dir = Path(prepared_dir)
    layout_path = prepared_dir/'structural_layout.json'
    manifest_path = prepared_dir/'canonical_manifest.json'
    layout = json.loads(layout_path.read_text(encoding='utf-8'))
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    canvas = manifest['canvas']
    count = sum(row.get('kind') == 'chart' for row in manifest.get('content',[]))
    result = route_metrics(canvas['width'],canvas['height'],list(layout['boxes'].values()),count)
    result.update(case_id=case_id or manifest['case_id'],prepared_dir=str(prepared_dir.resolve()),
        occupancy_source='canonical structural_layout.json boxes; exact clipped pixel-space union',
        layout_sha256=hashlib.sha256(layout_path.read_bytes()).hexdigest(),
        canonical_manifest_sha256=hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        elapsed_seconds=time.perf_counter()-started)
    return result


def build_routing_plan(source_run, output_dir, case_ids=None):
    source_run,output_dir = Path(source_run).resolve(),Path(output_dir).resolve()
    case_ids = case_ids or [p.name for p in sorted((source_run/'cases').glob('case_*')) if p.is_dir()]
    rows = [inspect_prepared(source_run/'cases'/case_id/'prepared',case_id) for case_id in case_ids]
    plan = dict(schema='riskscribe.unified.routing.v1',source_run=str(source_run),
        created_before_image_generation=True,api_calls=0,case_count=len(rows),cases=rows,
        route_counts={route:sum(r['route']==route for r in rows) for route in (ROUTE_A,ROUTE_B)},
        all_cases_under_one_second=all(r['elapsed_seconds']<1. for r in rows),
        formula_overlap_cases=[r['case_id'] for r in rows if r['formula_overlap']],
        metrics_are_geometry_only=True,manual_per_case_routing_rules=False)
    output_dir.mkdir(parents=True,exist_ok=True)
    path=output_dir/'routing_plan.json'
    path.write_text(json.dumps(plan,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')
    return plan


if __name__ == '__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--source-run',required=True)
    parser.add_argument('--output-dir',required=True)
    args=parser.parse_args()
    result=build_routing_plan(args.source_run,args.output_dir)
    print(json.dumps(dict(route_counts=result['route_counts'],cases=[dict(case_id=r['case_id'],
        occupied_ratio=r['occupied_ratio'],largest_open_window_ratio=r['largest_open_window_ratio'],
        chart_count=r['chart_count'],aspect_ratio=r['aspect_ratio'],route=r['route'],
        elapsed_seconds=r['elapsed_seconds']) for r in result['cases']]),indent=2))
