"""Production editorial foregrounds and passive native-content diagnostics.

Canonical content comes only from the frozen native SVG.  Colors, certified
non-data surfaces and outer component translations are styling/layout; native
words, glyph shapes and every remaining chart geometry attribute are immutable.
This module never calls an image model or a visual reviewer.
"""
from __future__ import annotations

import base64
import ast
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
from types import SimpleNamespace

import cv2
import numpy as np
from PIL import Image

HERE=Path(__file__).resolve().parent
_BASE=HERE.parent/'nonblocking_component_backing/native.py'
_spec=importlib.util.spec_from_file_location('_unified_frozen_cpu_native',_BASE)
base=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(base)
frozen=base.frozen
independent=base.independent
e=base.e
render_and_validate=base.render_and_validate


def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')


def _rgb(value):
    value=(value or '').strip().lower()
    named={'white':'#ffffff','black':'#000000','gray':'#808080','grey':'#808080','lightgray':'#d3d3d3','lightgrey':'#d3d3d3'}
    value=named.get(value,value)
    if re.fullmatch(r'#[0-9a-f]{3}',value):value='#'+''.join(c*2 for c in value[1:])
    if re.fullmatch(r'#[0-9a-f]{6}',value):return np.array([int(value[i:i+2],16) for i in (1,3,5)],dtype=float)
    match=re.fullmatch(r'rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,[^)]+)?\s*\)',value)
    if match:return np.array([int(n) for n in match.groups()],dtype=float)
    return None


def _hex(rgb):return '#%02x%02x%02x'%tuple(np.clip(np.rint(rgb),0,255).astype(int))


def _style(node):
    return {key.strip():value.strip() for key,value in re.findall(r'([\w-]+)\s*:\s*([^;]+)',node.get('style',''))}


def _paint(node,key):return _style(node).get(key,node.get(key))


def _set_paint(node,key,value):
    node.set(key,value)
    style=_style(node)
    if key in style:
        style[key]=value;node.set('style',';'.join(f'{a}:{b}' for a,b in style.items()))


def _bounds(box,width,height,pad=0):
    x,y,w,h=map(float,box)
    left=max(0,int(np.floor(x-pad)));top=max(0,int(np.floor(y-pad)))
    right=min(width,int(np.ceil(x+w+pad)));bottom=min(height,int(np.ceil(y+h+pad)))
    return [left,top,max(0,right-left),max(0,bottom-top)]


def _ratio(first,second):
    a=e.light(np.asarray(first));b=e.light(np.asarray(second))
    return (np.maximum(a,b)+.05)/(np.minimum(a,b)+.05)


def select_palette(art_direction,artwork=None,boxes=()):
    palette=art_direction.get('palette',art_direction) if isinstance(art_direction,dict) else {}
    paper=_rgb(palette.get('paper_hex'))
    if paper is None:paper=np.array([248.,243.,232.])
    sample_count=0;measured=None
    if artwork is not None:
        rgb=np.asarray(artwork,dtype=np.uint8)
        samples=[]
        for box in boxes:
            x,y,w,h=_bounds(box,rgb.shape[1],rgb.shape[0])
            crop=rgb[y:y+h,x:x+w]
            if not crop.size:continue
            neutral=(crop.max(axis=2).astype(int)-crop.min(axis=2).astype(int)<35)&(e.light(crop)>.72)
            if neutral.any():samples.append(crop[neutral][::max(1,int(neutral.sum()/3000))])
        if samples:
            stack=np.concatenate(samples);sample_count=len(stack)
            measured=np.median(stack,axis=0)
    # Preserve the director's chosen warm, cool mist, ivory or linen pigment.
    # Normalize luminance rather than imposing the old pilot's warm palette.
    # Sampling describes the model's paper; it must not pull the requested
    # archival endpoint down toward an unexpectedly dark model wash.
    endpoint=np.full(3,254.) if float(e.light(paper))<.90 else np.zeros(3)
    if abs(float(e.light(paper))-.90)>.004:
        for amount in np.linspace(0.,1.,1001):
            candidate=paper*(1-amount)+endpoint*amount
            if (float(e.light(paper))<.90 and float(e.light(candidate))>=.90) or (float(e.light(paper))>.90 and float(e.light(candidate))<=.90):
                paper=candidate;break
    paper=np.clip(paper,0,254)
    ink=_rgb(palette.get('ink_hex'))
    if ink is None:
        seed=_rgb(palette.get('accent_hex'))
        ink=seed*.40 if seed is not None else np.array([35.,39.,34.])
    for scale in np.linspace(1.,0.,501):
        candidate=np.rint(ink*scale)
        if float(_ratio(paper,candidate))>=6.:
            ink=candidate;break
    accent=_rgb(palette.get('accent_hex'))
    if accent is None:accent=np.array([71.,94.,77.])
    divider=paper*.68+accent*.32
    return dict(paper_hex=_hex(paper),ink_hex=_hex(ink),accent_hex=_hex(accent),
        divider_hex=_hex(divider),light_ink_hex='#FAF6EE',
        sampled_reading_pixels=sample_count,paper_luminance=float(e.light(paper)),
        measured_model_paper_hex=_hex(measured) if measured is not None else None,
        measured_model_paper_luminance=float(e.light(measured)) if measured is not None else None,
        paper_endpoint_source='Original topic-specific art_direction paper, luminance normalized to .90 with its chosen pigment retained',
        text_design_contrast=float(_ratio(paper,ink)),
        method='Existing art-direction pigments harmonized to measured warm reading paper; no LLM call')


def _smoothstep(low,high,value):
    x=np.clip((value-low)/(high-low),0.,1.)
    return x*x*(3.-2.*x)


def warm_material(rgb,paper_hex,*,return_mask=False):
    """Normalize calm material with an image-derived mask, never reading boxes."""
    raw=np.asarray(rgb,dtype=np.uint8)
    paper=_rgb(paper_hex)
    value=raw.astype(np.float32)
    light=e.light(value).astype(np.float32)
    # Broad material estimation and a separate fine component avoid flattening
    # cold-press grain. No content coordinates enter this computation.
    low_rgb=cv2.GaussianBlur(value,(0,0),2.0)
    low_light=cv2.GaussianBlur(light,(0,0),3.0)
    structure_light=cv2.GaussianBlur(light,(0,0),1.35)
    local_mean=cv2.GaussianBlur(structure_light,(0,0),5.0)
    variance=np.maximum(0,cv2.GaussianBlur(structure_light*structure_light,(0,0),5.0)-local_mean*local_mean)
    chroma=low_rgb.max(axis=2)-low_rgb.min(axis=2)
    neutral=1.-_smoothstep(60.,108.,chroma)
    calm=1.-_smoothstep(.00045,.0060,variance)
    light_material=_smoothstep(.48,.70,low_light)
    strength=cv2.GaussianBlur((neutral*calm*light_material).astype(np.float32),(0,0),12.)
    # Protect deep scenic pigment even when it neighbors a large calm surface.
    strength*= _smoothstep(.34,.63,low_light)
    strength[light<.22]=0.
    delta=(paper[None,None,:]-low_rgb)*strength[...,None]
    adapted=np.clip(np.rint(value+delta),0,255).astype(np.uint8)
    # Exact dark RGB preservation is useful both physically and for auditing.
    dark=light<.22;adapted[dark]=raw[dark]
    white=np.all(adapted==255,axis=2)
    if white.any():adapted[white]=np.rint(paper).astype(np.uint8)
    audit=dict(method='Full-image low-variance/low-chroma archival material normalization; no rectangular content fills',
        original_pure_white_pixels=int(np.count_nonzero(np.all(raw==255,axis=2))),
        output_pure_white_pixels=int(np.count_nonzero(np.all(adapted==255,axis=2))),
        changed_pixels=int(np.count_nonzero(np.any(raw!=adapted,axis=2))),
        paper_hex=paper_hex,paper_target_luminance=float(e.light(paper)),
        material_mask_space='Full image; no layout/reading-box input',
        material_mask_mean=float(strength.mean()),material_mask_maximum=float(strength.max()),
        protected_dark_scene_pixels=int(dark.sum()),changed_protected_dark_scene_pixels=int(np.count_nonzero(np.any(adapted!=raw,axis=2)&dark)),
        grain_method='Low-frequency RGB shifted toward themed paper; original high-frequency residual retained',
        rectangular_reading_box_fills=False,broad_whitening=False)
    quiet=strength>=.7
    before_grain=value-cv2.GaussianBlur(value,(0,0),1.3)
    after_float=adapted.astype(np.float32)
    after_grain=after_float-cv2.GaussianBlur(after_float,(0,0),1.3)
    before_rms=float(np.sqrt(np.mean(before_grain[quiet]**2))) if quiet.any() else None
    after_rms=float(np.sqrt(np.mean(after_grain[quiet]**2))) if quiet.any() else None
    audit.update(calm_material_pixels=int(quiet.sum()),
        calm_material_median_luminance_before=float(np.median(light[quiet])) if quiet.any() else None,
        calm_material_median_luminance_after=float(np.median(e.light(adapted[quiet]))) if quiet.any() else None,
        fine_grain_rms_before=before_rms,fine_grain_rms_after=after_rms,
        fine_grain_rms_ratio=after_rms/before_rms if before_rms else None)
    return (adapted,audit,strength) if return_mask else (adapted,audit)


def _parent_map(group):return {child:parent for parent in group.iter() for child in parent}


def strip_sterile_cards(group,box,*,protected=(),allow_chart=True):
    """Remove broad neutral non-data rects; a bound mark is never a card."""
    protected_ids={id(node) for node in protected}
    parents=_parent_map(group);removed=[]
    for node in list(group.iter()):
        if e.tag(node)!='rect' or id(node) in protected_ids:continue
        ancestry=[];ancestor=parents.get(node)
        while ancestor is not None:
            ancestry.append(ancestor);ancestor=parents.get(ancestor)
        if any(e.tag(parent) in {'defs','clipPath','mask'} or parent.get('data-text') is not None for parent in ancestry):continue
        try:w=float(node.get('width','0'));h=float(node.get('height','0'))
        except ValueError:continue
        fill=_rgb(_paint(node,'fill'));stroke=_rgb(_paint(node,'stroke'))
        neutral=lambda c:c is not None and float(c.min())>=220 and float(c.max()-c.min())<=24
        broad=w*h>=.20*float(box[2]*box[3]) and w>=.55*float(box[2]) and h>=.20*float(box[3])
        outlined=(fill is None and neutral(stroke) and w>=.8*box[2] and h>=.8*box[3])
        if allow_chart and broad and (neutral(fill) or outlined):
            parent=parents.get(node)
            if parent is not None:
                removed.append(dict(tag='rect',attributes=dict(node.attrib),reason='Broad neutral non-quantitative editorial surface'))
                parent.remove(node)
    return removed


def _quantitative_palette(group,chart,paper):
    binding=independent.bind_quantitative(group,chart)
    if not binding.get('passed'):
        return dict(passed=False,reason=binding.get('reason'),color_map={}),[]
    nodes=binding['nodes'];mapping={};used=set()
    for color in sorted(independent._paint_colors(nodes)):
        seed=_rgb(color);chosen=None
        for scale in np.linspace(1.,0.,1001):
            candidate=np.rint(seed*scale)
            text=_hex(candidate)
            if text in used:continue
            printed=paper*(1-230/255)+paper*candidate/255*(230/255)
            if float(_ratio(paper,printed))>=4.5:
                chosen=text;break
        if chosen is None:chosen=_hex(seed*.1)
        mapping[color]=chosen;used.add(chosen)
    text_descendants={id(n) for owner in independent._text_nodes(group) for n in owner.iter()}
    # Matching legend swatches keep their category colors in sync.  Reference
    # rules are harmonized separately and are not data geometry.
    for node in group.iter():
        if id(node) in text_descendants:continue
        for key in ('fill','stroke'):
            value=node.get(key,'').lower()
            if value in mapping:_set_paint(node,key,mapping[value])
    return dict(passed=True,color_map=mapping,injective=len(set(mapping.values()))==len(mapping),
        hue_preserving_darkening=True,geometry_changed=False,design_quantitative_ratio=4.5,
        canonical_binding_method=binding.get('method')),nodes


def _normalize_plan(plan):
    rows=plan.get('components',plan.get('content_plan',[]))
    if isinstance(rows,dict):rows=[dict(value,component_id=key) for key,value in rows.items()]
    return {row.get('component_id',row.get('id')):row for row in rows}


def _translate(row):
    if 'translation' in row:return [float(value) for value in row['translation']]
    before=row.get('original_ink_box',row.get('original_box'));after=row.get('new_box',row.get('box'))
    return [float(after[0]-before[0]),float(after[1]-before[1])]


def _geometry_inventory(group):
    result=[]
    def visit(node,chain=()):
        if node.get('data-text') is not None or e.tag(node) in {'defs','style','metadata','text','tspan'}:return
        transforms=chain+((node.get('transform'),) if node.get('transform') else ())
        if e.tag(node) in independent.SHAPES:
            result.append(dict(tag=e.tag(node),geometry={key:value for key,value in node.attrib.items() if key in independent.GEOMETRY},transforms=transforms))
        for child in node:visit(child,transforms)
    visit(group)
    return result


def _build(cache,plan,art_direction,artwork=None):
    source,_,packet,audit=frozen._source(cache['source_svg'])
    width=int(plan['width']);height=int(plan['height'])
    mode=plan.get('stage_mode',plan.get('mode','native_immersive'))
    if mode in {'side_bleed','left_side_bleed','right_side_bleed'}:
        canvas_valid=width==round(source.width*1.30) and height==source.height
    elif mode in {'top_hero_bleed','bottom_anchor_bleed'}:
        canvas_valid=width==source.width and height==round(source.height*1.32)
    else:
        canvas_valid=(width,height)==(source.width,source.height)
    if not canvas_valid:
        raise ValueError('Plan canvas must preserve native dimensions or use the routed +32% vertical / +30% horizontal expansion.')
    records={row['id']:row for row in packet['manifest']['content']}
    rows=_normalize_plan(plan)
    if set(rows)!={component.id for component in source.components}:raise ValueError('Spread plan must contain every native component once.')
    boxes=[rows[c.id].get('new_box',rows[c.id].get('box')) for c in source.components]
    palette=select_palette(art_direction,artwork,boxes)
    paper=_rgb(palette['paper_hex'])
    original=e.SafeET.fromstring(Path(cache['source_svg']).read_bytes())
    page=e.canvas(width,height)
    page.append(e.el('title',text=packet['manifest']['title']))
    page.append(e.el('metadata',{'id':'riskscribe-manifest'},json.dumps(packet,ensure_ascii=False,sort_keys=True)))
    for node in original:
        if e.tag(node) in {'defs','style'}:page.append(deepcopy(node))
    owner=e.el('g',{'id':'native-verified-content'});page.append(owner)
    fit_rows=[];styles=[];expected_groups={}
    for component,source_audit in zip(source.components,audit):
        group=deepcopy(frozen._original_group(component));identity=component.id
        record=records.get(identity,{})
        chart=record if record.get('kind')=='chart' else None
        protected=[]
        if chart:
            binding=independent.bind_quantitative(group,chart)
            if binding.get('passed'):protected=binding['nodes']
        removed=strip_sterile_cards(group,component.box,protected=protected,allow_chart=chart is None or bool(protected))
        expected_groups[identity]=deepcopy(group)
        row=rows[identity];box=list(map(float,row.get('new_box',row.get('box'))));dx,dy=_translate(row)
        if abs(float(row.get('scale',1))-1)>1e-12:raise ValueError('Editorial spread components cannot scale native chart/glyph geometry.')
        hero=False
        if artwork is not None and component.role=='kpi':
            x,y,w,h=_bounds(box,width,height)
            if w and h:hero=float(np.median(e.light(artwork[y:y+h,x:x+w])))<.30
        ink=palette['light_ink_hex'] if hero else palette['ink_hex']
        text_nodes=independent._text_nodes(group)
        for text in text_nodes:
            _set_paint(text,'fill',ink)
            for child in text.iter():
                if child is text:continue
                if _paint(child,'fill') not in (None,'none'):_set_paint(child,'fill',ink)
        quant,nodes=_quantitative_palette(group,chart,paper) if chart else ({'passed':True,'color_map':{}},[])
        protected_ids={id(node) for node in nodes}
        text_ids={id(n) for text in text_nodes for n in text.iter()}
        for node in group.iter():
            if id(node) in text_ids or id(node) in protected_ids:continue
            color=_rgb(_paint(node,'stroke'))
            if e.tag(node) in {'line','path','polyline','rect'} and color is not None and color.max()-color.min()<35:
                _set_paint(node,'stroke',palette['divider_hex'])
        # Pure white native paint is a styling color, never a geometry change.
        for node in group.iter():
            for key in ('fill','stroke','stop-color'):
                color=_rgb(_paint(node,key))
                if color is not None and np.all(color==255):_set_paint(node,key,palette['paper_hex'])
        blend='normal' if hero or component.role=='media' else 'multiply'
        wrapper=e.el('g',{'data-component':identity,'data-binding-id':identity,
            'style':'mix-blend-mode:'+blend,'transform':f'translate({dx:.12g} {dy:.12g})'})
        wrapper.append(group);owner.append(wrapper)
        surface=_bounds(box,width,height,3)
        fit_rows.append(dict(component_id=identity,box=box,surface_box=surface,scale=1.,
            protected_halo_box=_bounds(box,width,height,28),safety_halo_pixels=28,scenic_fade_clearance_pixels=36,
            translation=[dx,dy],ink=ink,ink_blend_mode=blend,
            native_reflow=dict(chart_plot_compacted=False,outlined_wordwrap_applied=False,plot_width_factor=1.,frozen_native_chart=True),
            original_display_strings=frozen.visible_lines(frozen._original_group(component))))
        styles.append(dict(component_id=identity,role=component.role,ink_hex=ink,blend=blend,
            dark_hero_preserved=hero,removed_source_cards=source_audit.get('removed_non_data_card_rectangles',[]),
            additional_removed_sterile_cards=removed,quantitative_palette=quant,
            section_rule_hex=palette['divider_hex'],native_geometry_scaled=False))
    reference=deepcopy(page)
    # Reference keeps native <use> elements so the unchanged validator can audit
    # their path expansion, while its canvas/style matches the allowed spread.
    frozen._expand_glyph_uses(page)
    return source,packet,page,reference,fit_rows,dict(palette=palette,components=styles),expected_groups


def canonical_preservation(cache,final_svg,plan,expected_groups=None):
    try:
        original=e.SafeET.fromstring(Path(cache['source_svg']).read_bytes())
        page=e.SafeET.fromstring(Path(final_svg).read_bytes())
        original_packet=independent._packet(original)
        complete=original_packet==independent._packet(page)
        before=independent._groups(original,source=True);after=independent._groups(page)
        definitions={n.get('id'):n for n in original.iter() if e.tag(n)=='path' and n.get('id')}
        source,_,_,_=frozen._source(cache['source_svg'])
        expected_groups=expected_groups or {}
        if not expected_groups:
            records={r['id']:r for r in original_packet['manifest']['content']}
            for component in source.components:
                cleaned=frozen._original_group(component);record=records.get(component.id,{})
                chart=record if record.get('kind')=='chart' else None
                binding=independent.bind_quantitative(cleaned,chart) if chart else {}
                strip_sterile_cards(cleaned,component.box,protected=binding.get('nodes',()),allow_chart=chart is None or bool(binding.get('passed')))
                expected_groups[component.id]=cleaned
        rows=_normalize_plan(plan);components=[]
        for component in source.components:
            identity=component.id;target=after.get(identity);source_group=before[identity]
            if target is None:
                components.append(dict(component_id=identity,wording_exact=False,glyphs_exact=False,chart_geometry_exact=False));continue
            native=independent._native_group(target,identity)
            expected=independent._native_group(expected_groups[identity],identity)
            dx,dy=_translate(rows[identity]);declared=target.get('transform','')
            translated=declared==f'translate({dx:.12g} {dy:.12g})' and 'scale' not in declared
            geometry=_geometry_inventory(expected)==_geometry_inventory(native)
            components.append(dict(component_id=identity,wording_exact=independent._words(source_group)==independent._words(target),
                display_strings_exact=frozen.visible_lines(source_group)==frozen.visible_lines(target),
                glyphs_exact=independent._glyph_identity(source_group,target,definitions),
                chart_geometry_exact=geometry if component.chart else True,
                native_nontext_geometry_exact=geometry,translation_only=translated,
                translation=[dx,dy],native_scale=1.))
        once=set(before)==set(after) and len(after)==len(before)
        passed=complete and once and all(all(row.get(key) is True for key in ('wording_exact','display_strings_exact','glyphs_exact','chart_geometry_exact','translation_only')) for row in components)
        return dict(schema='riskscribe.editorial_original_canonical.v1',passed=bool(passed),measured=True,
            source_svg_sha256=sha(cache['source_svg']),final_svg_sha256=sha(final_svg),
            complete_source_metadata_unchanged=complete,all_components_present_once=once,
            canonical_records=sum(len(row.get('table',{}).get('rows',[])) for row in original_packet['manifest']['content'] if row['kind']=='chart'),
            native_component_count=len(components),components=components,
            method='Original run03 metadata, words and glyphs; intrinsic chart geometry exact after declared decorative-surface removal; outer translations only',
            permitted_changes=['routed_canvas_expansion','component_translation','palette','certified_non_data_surfaces'],passive=True,export_veto=False)
    except Exception as error:
        return dict(passed=None,measured=False,error_class=type(error).__name__,error=independent.safe_message(error),passive=True,export_veto=False)


def prepare_foreground(cache,plan,art_direction,outdir):
    outdir=Path(outdir);outdir.mkdir(parents=True,exist_ok=True)
    source,packet,page,reference,fit_rows,style,expected=_build(cache,plan,art_direction)
    foreground=outdir/'native_foreground.svg';foreground.write_bytes(e.raw(page))
    reference_path=outdir/'expanded_reference.svg';reference_path.write_bytes(e.raw(reference))
    proof=canonical_preservation(cache,foreground,plan,expected)
    save(outdir/'canonical_preflight.json',proof);save(outdir/'native_style.json',style);save(outdir/'fit_plan.json',fit_rows)
    return dict(foreground_svg_path=str(foreground.resolve()),expanded_reference_path=str(reference_path.resolve()),
        width=int(plan['width']),height=int(plan['height']),fit_plan=fit_rows,style=style,diagnostics=dict(canonical=proof),
        api_calls=0,chart_geometry_scaled=False)


def _render(page,fit_rows,width,height,folder):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    svg=folder/'final_infographic.svg';png=folder/'final_infographic.png'
    svg.write_bytes(e.raw(page));save(folder/'fit_plan.json',fit_rows)
    try:browser=render_and_validate(svg,png,SimpleNamespace(width=width,height=height),fit_rows)
    except Exception as error:
        browser=dict(passed=False,status='diagnostic_error',error_class=type(error).__name__,
            error=independent.safe_message(error),png_renderer_fallback='CairoSVG',passive=True,export_veto=False)
        e.raster(page,width,height).convert('RGB').save(png)
    save(folder/'browser_validation.json',browser)
    return svg,png,browser


def _sample_check(alpha,background,printed,required,threshold):
    selected=alpha>=threshold
    if not selected.any():return dict(passed=True,applicable=False,pixels=0,passing_fraction=1.,minimum_ratio=None,required_ratio=required)
    ratio=_ratio(background[selected],printed[selected]);fraction=float(np.mean(ratio>=required))
    return dict(passed=fraction>=.99,applicable=True,pixels=int(selected.sum()),passing_fraction=fraction,
        minimum_ratio=float(ratio.min()),first_percentile_ratio=float(np.quantile(ratio,.01)),required_ratio=required,required_fraction=.99)


def _actual_components(svg,png,art,fit_rows,mask_dir,*,return_samples=False):
    page=e.SafeET.fromstring(Path(svg).read_bytes())
    masks=independent.render_outline_masks(svg,mask_dir)
    background=np.asarray(art,dtype=np.uint8);printed=np.asarray(Image.open(png).convert('RGB'))
    groups=independent._groups(page);packet=independent._packet(page)
    charts={r['id']:r for r in packet['manifest']['content'] if r['kind']=='chart'}
    result=[];sampling={}
    for row in fit_rows:
        identity=row['component_id'];group=groups[identity]
        text=independent.isolated_alpha(masks['text_alpha'],independent.mask_for(independent._text_nodes(group),page,background.shape[1],background.shape[0]))
        text_check=_sample_check(text,background,printed,4.5,245)
        mark=np.zeros_like(text)
        if identity in charts:
            native=independent._native_group(group,identity)
            binding=independent.bind_quantitative(native,charts[identity])
            if binding.get('passed'):
                mark=independent.isolated_alpha(masks['bar_alpha'],independent.mask_for(binding['nodes'],page,background.shape[1],background.shape[0]))
        mark_check=_sample_check(mark,background,printed,3.,230)
        selected=(text>=245)|(mark>=230)
        sample_luma=e.light(background[selected]) if selected.any() else np.array([1.])
        ratios_text=_ratio(background,printed)
        failed=((text>=245)&(ratios_text<4.5))|((mark>=230)&(ratios_text<3.))
        failed_luma=e.light(background[failed]) if failed.any() else np.array([1.])
        dark=bool(failed.any() and (float(np.quantile(failed_luma,.10))<.68 or float(np.median(failed_luma))<.72))
        result.append(dict(component_id=identity,box=row['box'],ink_blend_mode=row['ink_blend_mode'],
            protected_halo_box=row.get('protected_halo_box',_bounds(row['box'],background.shape[1],background.shape[0],28)),
            passed=bool(text_check['passed'] and mark_check['passed']),text_contrast=text_check,quantitative_contrast=mark_check,
            dark_brushstroke_detected=dark,background_median_luminance=float(np.median(sample_luma)),
            failing_sample_background_median_luminance=float(np.median(failed_luma)),
            measurement='Actual initial Chromium pixels at same-renderer native samples'))
        component_samples={}
        for name,alpha,threshold,minimum in (('text',text,245,4.5),('quantitative',mark,230,3.)):
            yy,xx=np.where(alpha>=threshold)
            raw_pixels=background[yy,xx].astype(float);actual=printed[yy,xx].astype(float)
            # The complete actual print captures reference rules, opacities and
            # any other native paint that an isolated glyph RGBA cannot model.
            factor=np.divide(actual,raw_pixels,out=np.zeros_like(actual),where=raw_pixels>0)
            component_samples[name]=dict(y=yy,x=xx,raw_rgb=raw_pixels,printed_rgb=actual,
                multiply_factor=np.clip(factor,0.,1.),required_ratio=minimum,
                zero_background_channels=int(np.count_nonzero(raw_pixels==0)))
        sampling[identity]=component_samples
    return (result,sampling) if return_samples else result


def _wash_prediction(candidate,record):
    output={};passed=True
    for name in ('text','quantitative'):
        samples=record[name]
        if not len(samples['x']):
            output[name]=dict(passed=True,applicable=False,pixels=0,passing_fraction=1.);continue
        background=candidate[samples['y'],samples['x']].astype(float)
        predicted=np.clip(np.rint(background*samples['multiply_factor']),0,255)
        ratio=_ratio(background,predicted);fraction=float(np.mean(ratio>=samples['required_ratio']))
        result=dict(passed=fraction>=.99,applicable=True,pixels=len(ratio),passing_fraction=fraction,
            minimum_ratio=float(ratio.min()),required_ratio=samples['required_ratio'],required_fraction=.99,
            calibrated_to_actual_initial_print=True,estimated=True,guaranteed=False,
            zero_initial_background_channels=samples['zero_background_channels'])
        output[name]=result;passed=passed and result['passed']
    return dict(passed=bool(passed),**output,estimated=True,guaranteed=False)


def component_washes(art,printed,rows,paper_hex,seed=0,*,samples=None):
    """Organic mist islands with a full core and outward-only tight feather."""
    raw=np.asarray(art,dtype=np.uint8);adapted=raw.copy();height,width=raw.shape[:2]
    alpha=np.zeros((height,width),np.float32);paper=_rgb(paper_hex)
    rng=np.random.default_rng(seed)
    noise=np.zeros((height,width),np.float32)
    for spacing,weight in ((120,7.5),(49,4.5),(21,2.2),(9,.8)):
        coarse=rng.normal(0,1,(max(2,height//spacing+2),max(2,width//spacing+2))).astype(np.float32)
        noise+=cv2.resize(coarse,(width,height),interpolation=cv2.INTER_CUBIC)*weight
    noise=np.clip(noise,-14.,14.)
    grain=cv2.GaussianBlur(raw.astype(np.float32),(0,0),.7)-cv2.GaussianBlur(raw.astype(np.float32),(0,0),1.3)
    plate=np.clip(paper[None,None,:]+np.clip(grain,-2.,2.)*.65,0,254)
    protected=np.zeros((height,width),bool)
    for row in rows:
        if row['passed'] or row['ink_blend_mode']=='normal':
            x,y,w,h=_bounds(row['box'],width,height,1);protected[y:y+h,x:x+w]=True
    distance_from_protected=cv2.distanceTransform((~protected).astype(np.uint8),cv2.DIST_L2,5) if protected.any() else np.full((height,width),100.,np.float32)
    protection_fade=_smoothstep(0.,10.,distance_from_protected)
    union=np.zeros((height,width),np.float32);cores={};targets=[]
    for row in rows:
        if row['passed'] or row['ink_blend_mode']=='normal' or not row.get('dark_brushstroke_detected',True):continue
        # The quiet core includes the exact 28px outer label/source halo used
        # by the blueprint; passing blocks stay excluded below. The additional
        # organic fade remains local rather than a page-wide whitening mask.
        core=np.zeros((height,width),np.uint8);x,y,w,h=_bounds(row['box'],width,height,28)
        core[y:y+h,x:x+w]=1
        outside=cv2.distanceTransform(1-core,cv2.DIST_L2,5)
        # A rounded-distance contour is expanded and displaced before its
        # feather. The entire original text/chart box plus4px remains solid.
        edge=18.+noise-outside
        shape=_smoothstep(-10.,0.,edge)
        shape[core>0]=1.
        shape*=protection_fade;shape[protected]=0.
        union=np.maximum(union,shape)
        cores[row['component_id']]=core.astype(bool);targets.append(row)
    count,labels=cv2.connectedComponents((union>0).astype(np.uint8),connectivity=8)
    records=[];islands=[]
    for label in range(1,count):
        region=labels==label
        associated=[row for row in targets if np.any(cores[row['component_id']]&region)]
        if not associated:
            union[region]=0.;continue
        shape=union*region
        choices=[round(.40+.02*i,2) for i in range(24)]
        has_samples=bool(samples) and all(row['component_id'] in samples for row in associated)
        if not has_samples:choices=[.62]
        evaluations=[];chosen=choices[-1];predictions={}
        for opacity in choices:
            a=shape*opacity
            candidate=np.rint(raw.astype(float)*(1-a[...,None])+plate*a[...,None]).astype(np.uint8)
            predictions={row['component_id']:_wash_prediction(candidate,samples[row['component_id']]) for row in associated} if has_samples else {}
            evaluations.append(dict(opacity=opacity,components=predictions))
            chosen=opacity
            if has_samples and all(value['passed'] for value in predictions.values()):break
        alpha=np.maximum(alpha,shape*chosen)
        island_id=len(islands)+1
        islands.append(dict(island_id=island_id,component_ids=[row['component_id'] for row in associated],
            fill_opacity=chosen,opacity_search=evaluations,
            predicted_contrast_passed=all(value['passed'] for value in predictions.values()) if has_samples else None))
        for row in associated:
            records.append(dict(component_id=row['component_id'],box=row['box'],island_id=island_id,fill_opacity=chosen,
                targeted_reason='Observed native text/quantitative contrast on a dark brushstroke',
                feather_pixels=10.,base_padding_pixels=18.,contour_jitter_pixels=14.,full_core_padding_pixels=28.,
                minimum_opacity_search=has_samples,predicted_contrast=predictions.get(row['component_id']),
                original_text_check=row['text_contrast'],original_mark_check=row['quantitative_contrast']))
    adapted=np.rint(raw.astype(float)*(1-alpha[...,None])+plate*alpha[...,None]).astype(np.uint8)
    return adapted,alpha,dict(applied=bool(records),components=records,coverage_fraction=float(np.mean(alpha>0)),
        islands=islands,opacity_range=[.40,.86],opacity_step=.02,
        method='Pixel-union organic distance contours; max alpha prevents overlap bars; native+28px clearance core and outward10px feather',
        changed_outside_wash_pixels=int(np.count_nonzero(np.any(adapted!=raw,axis=2)&(alpha==0))),
        changed_readable_or_hero_pixels=int(np.count_nonzero(np.any(adapted!=raw,axis=2)&protected)),
        cream_over_dark_hero=False,broad_whitening=False,passive=True,export_veto=False)


def _contrast_score(proof):
    """Rank only measured actual exported contrast, never predicted ink math."""
    rows=proof.get('components',[])
    if not rows:return (10**6,0.)
    checks=[r['text_contrast'] for r in rows if r.get('text_contrast',{}).get('pixels',0)>0]
    checks.extend(m['contrast'] for r in rows for m in r.get('quantitative_contrast',[]))
    return (sum(not c.get('passed',False) for c in checks),-sum(c.get('passing_fraction',0.) for c in checks))


def _pigment_pass(reference,previous,artwork,target,outdir):
    """Strengthen certified pigment; no contour/word/data/position changes."""
    previous=Path(previous);outdir=Path(outdir)
    page=e.SafeET.fromstring((previous/'final_infographic.svg').read_bytes())
    width,height=independent._canvas(page);back=np.asarray(Image.open(artwork).convert('RGB'),dtype=float)
    masks=independent.render_outline_masks(previous/'final_infographic.svg',previous/'chromium_alpha')
    plans=read(previous/'fit_plan.json');by_id={r['component_id']:r for r in plans}
    # Bind only the two original proven functions to the unchanged validator.
    # No historical module imports or shared sys.path/sys.modules mutation.
    pigment_path=HERE.parent/'adaptive_decoration_v2/native_ink.py'
    tree=ast.parse(pigment_path.read_text(encoding='utf-8'))
    functions=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in {'_check_quantitative_target','_synchronize_quantitative'}]
    if len(functions)!=2:raise ValueError('Frozen native pigment helper contract changed.')
    namespace=dict(vars(independent),QUANTITATIVE_HEADROOM_RATIO=4.5)
    exec(compile(ast.Module(body=functions,type_ignores=[]),str(pigment_path),'exec'),namespace)
    quantitative=namespace['_synchronize_quantitative'](reference,page,by_id,back,masks,width,height,target_ratio=target)
    traces=[];groups=independent._groups(page)
    # Matching legend pigments follow the proved quantitative color map. The
    # original chart geometry audit remains independent of every paint edit.
    for change in quantitative:
        group=groups[change['component_id']]
        text_ids={id(n) for text in independent._text_nodes(group) for n in text.iter()}
        for node in group.iter():
            if id(node) in text_ids:continue
            for key in ('fill','stroke'):
                value=(_paint(node,key) or '').lower()
                if value in change['color_map']:_set_paint(node,key,change['color_map'][value])
    for identity,group in groups.items():
        texts=independent._text_nodes(group)
        if not texts:continue
        alpha=independent.isolated_alpha(masks['text_alpha'],independent.mask_for(texts,page,width,height))
        selected=alpha>=245
        if not selected.any():continue
        aa=alpha[selected,None]/255.;background=back[selected];luma=e.light(background)
        row=by_id[identity];seed=_rgb(row.get('ink') or texts[0].get('fill'))
        mode=independent._blend_mode(group,row)
        light=mode=='normal' and float(e.light(seed))>float(np.median(luma))
        endpoint=np.full(3,254.) if light else np.zeros(3);chosen=None;achieved=None
        for required in (target,4.5):
            for amount in np.linspace(0.,1.,101):
                color=np.rint(seed*(1-amount)+endpoint*amount)
                paint=color if mode=='normal' else background*color/255.
                printed=background*(1-aa)+paint*aa
                ratios=_ratio(background,printed);fraction=float(np.mean(ratios>=required))
                if fraction>=.99:chosen=_hex(color);achieved=required;break
            if chosen is not None:break
        if chosen is None:
            traces.append(dict(component_id=identity,changed=False,endpoint_cannot_meet_minimum=True));continue
        for text in texts:
            _set_paint(text,'fill',chosen)
            for child in text.iter():
                if child is not text and _paint(child,'fill') not in (None,'none'):_set_paint(child,'fill',chosen)
        row['ink']=chosen
        traces.append(dict(component_id=identity,original_ink=_hex(seed),synchronized_ink=chosen,
            target_ratio=target,achievable_target_ratio=achieved,descendant_glyph_fills_synced=True))
    svg,png,browser=_render(page,plans,width,height,outdir)
    return dict(svg=svg,png=png,browser=browser,plans=plans,quantitative=quantitative,text=traces)


def _palette_reference(reference,final_page):
    """Mirror final paint onto unchanged native-use geometry for fixed-canvas QA."""
    result=deepcopy(reference)
    before=independent._groups(result);after=independent._groups(final_page)
    packet=independent._packet(result)
    charts={r['id']:r for r in packet['manifest']['content'] if r['kind']=='chart'}
    for identity,group in before.items():
        target=after[identity]
        source_text=independent._text_nodes(group);final_text=independent._text_nodes(target)
        for text,other in zip(source_text,final_text):
            color=_paint(other,'fill')
            if color:
                _set_paint(text,'fill',color)
                for child in text.iter():
                    if child is not text and _paint(child,'fill') not in (None,'none'):_set_paint(child,'fill',color)
        if identity in charts:
            a=independent.bind_quantitative(independent._native_group(group,identity),charts[identity])
            b=independent.bind_quantitative(independent._native_group(target,identity),charts[identity])
            if a.get('passed') and b.get('passed'):
                mapping={}
                for left,right in zip(a['nodes'],b['nodes']):
                    for key in ('fill','stroke'):
                        old=_paint(left,key);new=_paint(right,key)
                        if old and new:mapping[old.lower()]=new
                text_ids={id(n) for text in source_text for n in text.iter()}
                for node in group.iter():
                    if id(node) in text_ids:continue
                    for key in ('fill','stroke'):
                        value=(_paint(node,key) or '').lower()
                        if value in mapping:_set_paint(node,key,mapping[value])
    return result


def _bounded_pigments(cache,plan,reference,expected,artwork,outdir,proof,browser):
    """At most three CPU pigment candidates; export the best measured result."""
    outdir=Path(outdir);best=outdir;best_proof=proof;best_browser=browser;history=[];warnings=[]
    initial_reference_sha256=sha(outdir/'expanded_reference.svg')
    if 0<_contrast_score(proof)[0]<10**6:
        for index,target in enumerate((6.,9.,15.),1):
            folder=outdir/'pigment_strengthening'/f'pass_{index:02d}'
            try:
                prior=e.SafeET.fromstring((best/'final_infographic.svg').read_bytes())
                prior_reference=_palette_reference(reference,prior)
                candidate=_pigment_pass(prior_reference,best,artwork,target,folder)
                candidate_reference=_palette_reference(reference,e.SafeET.fromstring(candidate['svg'].read_bytes()))
                reference_path=folder/'expanded_reference.svg';reference_path.write_bytes(e.raw(candidate_reference))
                # Paint normalization is explicit in the reference, while the
                # original source remains the separate geometry/fact authority.
                rows=candidate['plans']
                for row in rows:row.pop('quantitative_palette_sync',None)
                save(folder/'fit_plan.json',rows)
                candidate_proof=independent.validate_fit(folder,reference_path,artwork)
                original_audit=canonical_preservation(cache,candidate['svg'],plan,expected)
                score=_contrast_score(candidate_proof)
                record=dict(target_ratio=target,actual_contrast_failures=score[0],
                    original_canonical_passed=original_audit.get('passed'),
                    independent_passed=candidate_proof.get('passed'),
                    text=candidate['text'],quantitative=candidate['quantitative'],
                    foreground_geometry_changed=False,artwork_changed=False,api_calls=0)
                history.append(record);save(folder/'pigment_receipt.json',record)
                if original_audit.get('passed') and score<_contrast_score(best_proof):
                    best=folder;best_proof=candidate_proof;best_browser=candidate['browser']
                if _contrast_score(best_proof)[0]==0:break
            except Exception as error:
                message=independent.safe_message(error)
                history.append(dict(target_ratio=target,status='diagnostic_error',error=message,api_calls=0))
                warnings.append(dict(stage='cpu_pigment_strengthening',target_ratio=target,error=message))
    if best!=outdir:
        # Keep the original paper-adapted evidence before selecting a CPU pass.
        baseline=outdir/'pigment_strengthening'/'baseline';baseline.mkdir(parents=True,exist_ok=True)
        for name in ('final_infographic.svg','final_infographic.png','fit_plan.json','browser_validation.json','independent_pixel_validation.json','expanded_reference.svg'):
            if (outdir/name).is_file():shutil.copyfile(outdir/name,baseline/name)
            if (best/name).is_file():shutil.copyfile(best/name,outdir/name)
        for name in ('browser','chromium_alpha'):
            if (best/name).is_dir():shutil.copytree(best/name,outdir/name,dirs_exist_ok=True)
        # Proof paths/hashes are rebound to the retained final location.
        best_proof=independent.validate_fit(outdir,outdir/'expanded_reference.svg',artwork)
    receipt=dict(applied=best!=outdir,maximum_cpu_passes=3,passes=history,
        initial_style_reference_sha256=initial_reference_sha256,
        final_style_reference_sha256=sha(outdir/'expanded_reference.svg'),
        selected_actual_contrast_failures=_contrast_score(best_proof)[0],
        original_canonical_authority=cache['source_svg'],geometry_changed=False,
        artwork_changed=False,wording_or_data_changed=False,api_calls=0,passive=True,export_veto=False)
    save(outdir/'pigment_strengthening.json',receipt)
    return best_proof,best_browser,receipt,warnings


def _compose_once(cache,plan,artwork,outdir,art_direction):
    """Always export native PNG/SVG; all diagnostic outcomes are passive."""
    outdir=Path(outdir).resolve();outdir.mkdir(parents=True,exist_ok=True)
    width,height=int(plan['width']),int(plan['height'])
    raw=np.asarray(Image.open(artwork).convert('RGB'))
    if raw.shape[:2]!=(height,width):
        raw=np.asarray(Image.open(artwork).convert('RGB').resize((width,height),Image.Resampling.LANCZOS))
    palette=select_palette(art_direction,raw,[r.get('new_box',r.get('box')) for r in _normalize_plan(plan).values()])
    material,material_audit,material_mask=warm_material(raw,palette['paper_hex'],return_mask=True)
    material_path=outdir/'material_artwork.png';Image.fromarray(material).save(material_path)
    material_mask_path=outdir/'material_normalization_mask.png';Image.fromarray(np.rint(material_mask*255).astype(np.uint8)).save(material_mask_path)
    material_audit['material_mask_path']=str(material_mask_path)
    source,packet,page,reference,fit_rows,style,expected=_build(cache,plan,art_direction,material)
    reference_path=outdir/'expanded_reference.svg';reference_path.write_bytes(e.raw(reference))
    save(outdir/'native_style.json',style)
    def with_art(rgb):
        current=deepcopy(page)
        image=e.el('image',dict(x=0,y=0,width=width,height=height,
            href='data:image/png;base64,'+base64.b64encode(Path(rgb).read_bytes()).decode()))
        owner=next(n for n in current if n.get('id')=='native-verified-content')
        current.insert(list(current).index(owner),image)
        return current
    initial_svg,initial_png,initial_browser=_render(with_art(material_path),fit_rows,width,height,outdir/'initial_native_composite')
    warnings=[]
    try:
        raw_checks,contrast_samples=_actual_components(initial_svg,initial_png,material,fit_rows,outdir/'initial_native_composite/chromium_alpha',return_samples=True)
        adapted,alpha,safeguard=component_washes(material,np.asarray(Image.open(initial_png).convert('RGB')),raw_checks,
            style['palette']['paper_hex'],seed=int(hashlib.sha256(cache['source_svg_sha256'].encode()).hexdigest()[:8],16),samples=contrast_samples)
    except Exception as error:
        raw_checks=[];adapted=material.copy();alpha=np.zeros((height,width),np.float32)
        safeguard=dict(applied=False,coverage_fraction=0.,diagnostic_error=independent.safe_message(error),passive=True,export_veto=False)
        warnings.append(dict(stage='contrast_safeguard_measurement',error=independent.safe_message(error)))
    adapted_path=outdir/'adapted_artwork.png';Image.fromarray(adapted).save(adapted_path)
    Image.fromarray(np.rint(alpha*255).astype(np.uint8)).save(outdir/'safeguard_alpha.png')
    svg,png,browser=_render(with_art(adapted_path),fit_rows,width,height,outdir)
    try:proof=independent.validate_fit(outdir,reference_path,adapted_path)
    except Exception as error:proof=dict(passed=False,error_class=type(error).__name__,error=independent.safe_message(error),passive=True)
    try:
        proof,browser,pigments,pigment_warnings=_bounded_pigments(cache,plan,reference,expected,adapted_path,outdir,proof,browser)
        warnings.extend(pigment_warnings)
    except Exception as error:
        pigments=dict(applied=False,diagnostic_error=independent.safe_message(error),api_calls=0,passive=True,export_veto=False)
        warnings.append(dict(stage='cpu_pigment_strengthening',error=independent.safe_message(error)))
    canonical=canonical_preservation(cache,svg,plan,expected)
    save(outdir/'canonical_preservation.json',canonical)
    style['actual_final_component_ink']={r['component_id']:r.get('ink') for r in read(outdir/'fit_plan.json')}
    style['bounded_pigment_strengthening_applied']=pigments.get('applied',False)
    save(outdir/'native_style.json',style)
    diagnostic=base._diagnostic_summary(proof,browser)
    diagnostic['canonical']=canonical
    diagnostic['expanded_reference']=dict(source_reference_path=str(reference_path),source_reference_sha256=sha(reference_path),
        original_run03_svg_sha256=cache['source_svg_sha256'],canvas_normalized=True,allowed_palette_normalized=True,
        original_canonical_audit_passed=canonical.get('passed'),
        explanation='Independent fixed-canvas validator uses expanded styled reference; original words/glyphs/chart geometry are audited separately against the frozen run03 source.')
    final_rgb=np.asarray(Image.open(png).convert('RGB'))
    reading=[]
    for row in fit_rows:
        x,y,w,h=_bounds(row['box'],width,height);crop=adapted[y:y+h,x:x+w]
        reading.append(dict(component_id=row['component_id'],median_luminance=float(np.median(e.light(crop))),
                            luminance_variance=float(np.var(e.light(crop)))))
    material_audit.update(final_pure_white_pixels=int(np.count_nonzero(np.all(final_rgb==255,axis=2))),
                          reading_surfaces=reading,no_pure_white_passed=not np.any(np.all(final_rgb==255,axis=2)))
    for value in diagnostic.values():
        if isinstance(value,dict):value.update(passive=True,export_veto=False)
    result=dict(final_png_path=str(png),final_svg_path=str(svg),artwork_path=str(adapted_path),
        original_artwork_path=str(Path(artwork).resolve()),material_artwork_path=str(material_path),
        expanded_reference_path=str(reference_path),diagnostics=diagnostic,
        raw_component_contrast=raw_checks,safeguard=safeguard,material=material_audit,style=style,
        pigment_strengthening=pigments,
        chart_geometry_scaled=False,component_translation_only=True,warnings=warnings,
        api_calls=0,vlm_reviews=0,exported=True,export_veto=False)
    save(outdir/'native_composition.json',result)
    return result


def _composition_request(cache,plan,artwork,direction):
    canonical=lambda value:hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    return dict(schema='riskscribe.unified.native_composition_request.v1',source_svg_sha256=sha(cache['source_svg']),
        artwork_sha256=sha(artwork),layout_sha256=canonical(plan),art_direction_sha256=canonical(direction),
        native_runtime_sha256=sha(__file__),api_calls=0)


def compose(cache,plan,artwork,outdir,art_direction):
    """Resume exact complete exports or retain incomplete evidence separately."""
    root=Path(outdir).resolve();root.mkdir(parents=True,exist_ok=True)
    request=_composition_request(cache,plan,artwork,art_direction)
    request_path=root/'composition_request.json';receipt_path=root/'native_composition.json'
    if request_path.exists() and read(request_path)!=request:
        raise ValueError('Native composition inputs/runtime changed; preserve this run and use a new output directory.')
    if receipt_path.exists() and request_path.exists():
        receipt=read(receipt_path);artifacts=receipt.get('retained_artifact_sha256',{})
        if artifacts and all(Path(p).is_file() and sha(p)==expected for p,expected in artifacts.items()):
            return dict(receipt,completed_native_export_reused=True,api_calls=0,vlm_reviews=0)
        if artifacts:raise ValueError('A completed native export differs from its retained artifact hashes.')
    if not request_path.exists():save(request_path,request)
    target=root
    if (root/'initial_native_composite').exists() or (root/'browser').exists():
        index=2
        while (root/f'cpu_recovery_{index:02d}').exists():index+=1
        target=root/f'cpu_recovery_{index:02d}'
    result=_compose_once(cache,plan,artwork,target,art_direction)
    retained=[result[k] for k in ('final_png_path','final_svg_path','artwork_path','expanded_reference_path')]
    result.update(composition_request=request,composition_directory=str(target),
        retained_artifact_sha256={str(Path(p).resolve()):sha(p) for p in retained},
        incomplete_evidence_preserved=target!=root)
    save(receipt_path,result)
    if target!=root:save(target/'native_composition.json',result)
    return result


def emergency_export(cache,plan,outdir,art_direction=None,error=None):
    """Opaque exact native content when a normal composition cannot complete.

    This CPU fallback makes no aesthetic or Chromium/WCAG claim. Native owner
    wrappers, glyph expansion and translation declarations remain normal so a
    direct original canonical audit is measured rather than approximated.
    """
    outdir=Path(outdir).resolve();outdir.mkdir(parents=True,exist_ok=True)
    if art_direction is None:
        try:art_direction=read(cache['art_direction_path'])
        except Exception:art_direction={}
    source,packet,page,reference,fit_rows,style,expected=_build(cache,plan,art_direction)
    width,height=int(plan['width']),int(plan['height'])
    art=outdir/'emergency_paper.png';Image.new('RGB',(width,height),style['palette']['paper_hex']).save(art)
    image=e.el('image',dict(x=0,y=0,width=width,height=height,
        href='data:image/png;base64,'+base64.b64encode(art.read_bytes()).decode()))
    owner=next(n for n in page if n.get('id')=='native-verified-content')
    page.insert(list(page).index(owner),image)
    svg=outdir/'final_infographic.svg';png=outdir/'final_infographic.png'
    svg.write_bytes(e.raw(page));e.raster(page,width,height).convert('RGB').save(png)
    reference_path=outdir/'expanded_reference.svg';reference_path.write_bytes(e.raw(reference))
    save(outdir/'fit_plan.json',fit_rows)
    facts=canonical_preservation(cache,svg,plan,expected);save(outdir/'canonical_preservation.json',facts)
    unmeasured=dict(passed=None,measured=False,status='unmeasured_emergency_export',passive=True,export_veto=False)
    result=dict(final_svg_path=str(svg),final_png_path=str(png),artwork_path=str(art),expanded_reference_path=str(reference_path),
        diagnostics=dict(canonical=facts,chromium=dict(unmeasured),wcag=dict(unmeasured)),
        warnings=[dict(stage='emergency_native_export',error=independent.safe_message(error) if error else None,artistic_success=False)],
        style=style,emergency_paper_only=True,chart_geometry_scaled=False,component_translation_only=True,
        api_calls=0,vlm_reviews=0,exported=True,export_veto=False)
    save(outdir/'native_composition.json',result)
    return result


def render_original(cache,outpath):
    root=e.SafeET.fromstring(Path(cache['source_svg']).read_bytes())
    width,height=independent._canvas(root)
    path=Path(outpath);path.parent.mkdir(parents=True,exist_ok=True)
    e.raster(root,width,height).convert('RGB').save(path)
    return str(path.resolve())
