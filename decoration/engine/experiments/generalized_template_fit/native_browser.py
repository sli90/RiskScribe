"""Verify/export native SVG with an isolated local Chromium; no remote calls."""
from pathlib import Path
import json
import subprocess
from PIL import Image


def _path(value):
    value=str(Path(value).resolve())
    if value.startswith('\\\\?\\UNC\\'):return '\\\\'+value[8:]
    return value[4:] if value.startswith('\\\\?\\') else value


def render_and_validate(svg,png,source,plan):
    svg=Path(svg);png=Path(png);folder=svg.parent/'browser'
    if folder.exists():
        raise ValueError('Preserve browser validation evidence; use a new fit directory.')
    folder.mkdir();geometry=folder/'geometry.json';rendered=folder/'rendered.png'
    command=['node','--preserve-symlinks','--preserve-symlinks-main',str(Path(__file__).with_suffix('.cjs')),
        '--source',_path(svg),'--output',_path(geometry),'--raster',_path(rendered),
        '--minimum-free','0','--max-dimension','16000','--max-svg-mb','64']
    process=subprocess.run(command,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=180,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    (folder/'command.log').write_text(process.stdout+'\n'+process.stderr,encoding='utf-8')
    if process.returncode:raise RuntimeError('Native SVG browser export failed; see '+str(folder/'command.log'))
    measured=json.loads(geometry.read_text(encoding='utf-8'));issues=[]
    by_id={c['id']:c for c in measured['components']}
    if len(by_id)!=len(plan):issues.append('Browser native component count differs from the measured fit.')
    if measured.get('font_warnings'):issues.append('A declared native font is unavailable.')
    if measured.get('out_of_canvas_text') or measured.get('out_of_canvas_components'):issues.append('Browser geometry leaves the canvas.')
    overflows=[];metric_overhangs=[];missing_ink=[]
    for row in plan:
        component=by_id.get(row['component_id'])
        if component is None:issues.append('Missing native component '+row['component_id']);continue
        surface=row.get('surface_box',row['box']);x,y,w,h=surface
        for index,node in enumerate(component.get('text_nodes',[])):
            if not node.get('text','').strip():continue
            bounds=node.get('pixel_ink_bounds')
            if not bounds or node.get('pixel_ink_error'):
                missing_ink.append(dict(component_id=row['component_id'],text_node_index=index,
                    error=node.get('pixel_ink_error','Actual Chromium text ink bounds are missing.')))
                continue
            def outside(box):
                return (box['x']<x-.5 or box['y']<y-.5 or
                    box['x']+box['width']>x+w+.5 or box['y']+box['height']>y+h+.5)
            if outside(bounds):
                overflows.append(dict(component_id=row['component_id'],text_node_index=index,
                    bounds=bounds,dom_bounds=node['canvas_bounds'],painted_surface=surface,
                    measurement='actual Chromium glyph alpha > 0'))
            elif outside(node['canvas_bounds']):
                metric_overhangs.append(dict(component_id=row['component_id'],text_node_index=index,
                    dom_bounds=node['canvas_bounds'],pixel_ink_bounds=bounds,painted_surface=surface,
                    note='Font metric/em-box overhang only; complete rendered glyph alpha remains inside the painted surface.'))
            if node.get('pixel_ink_within_canvas') is not True:
                issues.append('Actual Chromium text ink leaves the native canvas: '+row['component_id'])
    if missing_ink:issues.append('A nonempty native text node lacks actual Chromium glyph ink measurement.')
    if overflows:issues.append('Actual Chromium text ink leaves its detected painted surface.')
    image=Image.open(rendered)
    if image.size!=(source.width,source.height):issues.append('Browser export changed the native canvas.')
    if image.convert('RGBA').getchannel('A').getextrema()!=(255,255):issues.append('Final composite is not opaque.')
    image.convert('RGB').save(png)
    return dict(schema='riskscribe.native_surface_browser.v1',passed=not issues,issues=issues,
        measured_text_node_count=measured['text_node_count'],native_component_count=len(by_id),
        missing_font_count=len(measured.get('font_warnings',[])),boundary_overflows=overflows,
        font_metric_overhangs=metric_overhangs,missing_pixel_ink_bounds=missing_ink,
        text_boundary_measurement='Complete text-node Chromium SVG-to-Canvas alpha > 0; unchanged 0.5px edge tolerance.',
        canvas=[source.width,source.height],renderer='isolated local Chromium, native SVG CSS blend modes',
        published_png_from_exact_exported_svg=True,user_browser_profile_used=False,remote_calls=0)
