"""Measured editorial stage allocation with translation-only native content.

The original canvas width, all glyph outlines and every chart coordinate remain
unchanged. Empty vertical gaps are the resource used to reserve a large scenic
stage on the 32%-taller sheet. This module never calls a model or edits inputs.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw
from scipy.optimize import linprog

HERE=Path(__file__).resolve().parent
_search=list(sys.path)
try:
    # The sibling pilot also owns native.py. Never populate or reuse its public
    # module name when loading a read-only reference implementation.
    _reference=HERE.parent/'nonblocking_component_backing/native.py'
    _spec=importlib.util.spec_from_file_location('editorial_spread_layout_cpu_reference',_reference)
    _cpu_native=importlib.util.module_from_spec(_spec)
    sys.modules[_spec.name]=_cpu_native
    _spec.loader.exec_module(_cpu_native)
finally:
    sys.path[:]=_search
frozen=_cpu_native.frozen


def _save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')


def _intersection(a,b):
    return max(0.,min(a[0]+a[2],b[0]+b[2])-max(a[0],b[0]))*max(0.,min(a[1]+a[3],b[1]+b[3])-max(a[1],b[1]))


def _structure(width,height,components):
    titles=[row for row in components if row['role']=='title']
    title=max(titles,key=lambda row:row['original_ink_box'][2]*row['original_ink_box'][3]) if titles else None
    title_fraction=title['original_ink_box'][3]/height if title else 0.
    title_width=title['original_ink_box'][2]/width if title else 0.
    # A broad multiline heading offers an intentional open-sky reading anchor.
    # Compact headings and wide column structures keep their data at the top.
    strong=bool(title and title_fraction>=.07 and title_width>=.65 and height>=width)
    mode='top_hero_bleed' if strong else 'bottom_anchor_bleed'
    occupancy=sum(row['original_ink_box'][2]*row['original_ink_box'][3] for row in components)/(width*height)
    # Count spatial columns without relying on semantic IDs or dataset names.
    centers=sorted(row['original_ink_box'][0]+row['original_ink_box'][2]/2 for row in components if row['role'] not in {'title','source'})
    clusters=[]
    for center in centers:
        if not clusters or center-clusters[-1][-1]>.13*width:clusters.append([center])
        else:clusters[-1].append(center)
    fraction=.34 if occupancy<.52 else (.32 if occupancy<.66 else .30)
    if strong:fraction=.34  # The title shares calm sky; keep a generous scene below it.
    return dict(stage_mode=mode,title_id=title['component_id'] if title else None,
        strong_open_sky_title=strong,title_height_fraction=title_fraction,title_width_fraction=title_width,
        native_footprint_density=occupancy,spatial_column_count=len(clusters),
        aspect_ratio=width/height,preferred_scenic_fraction=fraction,
        decision='Broad multiline title receives open sky.' if strong else 'Compact heading/column spread retains a top data region.')


def _relations(components,declared=()):
    by_id={row['component_id']:row for row in components};before=set()
    for relation in declared:
        if len(relation)==3 and relation[0]=='before' and relation[1] in by_id and relation[2] in by_id:
            before.add((relation[1],relation[2]))
    # Every vertically separated pair with overlapping x footprints retains
    # its source order. Thus fixed x positions cannot create new collisions.
    for i,a in enumerate(components):
        ax,ay,aw,ah=a['original_ink_box']
        for b in components[i+1:]:
            bx,by,bw,bh=b['original_ink_box']
            if min(ax+aw,bx+bw)<=max(ax,bx):continue
            if ay+ah<=by:before.add((a['component_id'],b['component_id']))
            elif by+bh<=ay:before.add((b['component_id'],a['component_id']))
    return sorted(before)


def _solve(width,height,expanded_height,components,relations,mode,stage_height,title_id,margin,gap):
    count=len(components);index={row['component_id']:i for i,row in enumerate(components)}
    title_index=index.get(title_id) if mode=='top_hero_bleed' else None
    if mode=='bottom_anchor_bleed':
        data_top=margin;data_bottom=expanded_height-stage_height-margin
        target=[row['original_ink_box'][1] for row in components]
    else:
        data_top=stage_height+gap;data_bottom=expanded_height-margin
        body=[row for i,row in enumerate(components) if i!=title_index]
        original_top=min(row['original_ink_box'][1] for row in body)
        original_bottom=max(row['original_ink_box'][1]+row['original_ink_box'][3] for row in body)
        slack=max(0.,data_bottom-data_top-(original_bottom-original_top))
        shift=data_top+slack/2-original_top
        target=[max(margin,row['original_ink_box'][1]) if i==title_index else row['original_ink_box'][1]+shift for i,row in enumerate(components)]
    bounds=[]
    for i,row in enumerate(components):
        h=row['original_ink_box'][3]
        if i==title_index:
            top=max(margin,row['original_ink_box'][1]);bounds.append((top,top))
            if top+h>stage_height-gap:return None
        else:
            if data_top+h>data_bottom:return None
            bounds.append((data_top,data_bottom-h))
    bounds += [(0,None)]*count
    matrix=[];limits=[]
    for first,second in relations:
        a,b=index[first],index[second];constraint=np.zeros(2*count)
        constraint[a]=1;constraint[b]=-1
        matrix.append(constraint);limits.append(-components[a]['original_ink_box'][3]-gap)
    # L1 displacement from the source-relative ideal keeps intact column rhythm.
    for i,desired in enumerate(target):
        one=np.zeros(2*count);one[i]=1;one[count+i]=-1
        matrix.append(one);limits.append(desired)
        two=np.zeros(2*count);two[i]=-1;two[count+i]=-1
        matrix.append(two);limits.append(-desired)
    objective=np.r_[np.full(count,.00001),np.ones(count)]
    result=linprog(objective,A_ub=np.asarray(matrix),b_ub=np.asarray(limits),bounds=bounds,method='highs')
    if not result.success:return None
    positions=[int(round(v)) for v in result.x[:count]]
    return positions,dict(solver='SciPy/HiGHS linear programming',status=result.message,
        objective=float(result.fun),data_y_range=[int(data_top),int(data_bottom)],minimum_target_gap=gap,
        whole_native_components_translated_only=True,chart_geometry_scaled=False,glyphs_scaled=False)


def plan_geometry(width,height,components,relations=()):
    """Pure layout core; semantic identifiers never participate in decisions."""
    width,height=int(width),int(height);expanded=int(round(height*1.32))
    rows=[dict(row,original_ink_box=list(map(int,row['original_ink_box']))) for row in components]
    structure=_structure(width,height,rows);before=_relations(rows,relations)
    margin=max(24,round(min(width,height)*.025));gap=max(20,round(min(width,height)*.02))
    mode=structure['stage_mode'];preferred=structure['preferred_scenic_fraction']
    fractions=sorted((.28,.29,.30,.31,.32,.33,.34),key=lambda f:(abs(f-preferred),-f))
    attempts=[];selected=None
    # Alternate placement is a measured fallback, not a per-case visual rule.
    for candidate_mode in (mode,'bottom_anchor_bleed' if mode=='top_hero_bleed' else 'top_hero_bleed'):
        for fraction in fractions:
            stage_height=max(math.ceil(.28*expanded),min(math.floor(.34*expanded),round(fraction*expanded)))
            solved=_solve(width,height,expanded,rows,before,candidate_mode,stage_height,structure['title_id'],margin,gap)
            attempts.append(dict(mode=candidate_mode,scenic_fraction=stage_height/expanded,feasible=solved is not None))
            if solved is not None:
                selected=(candidate_mode,stage_height,solved);break
        if selected:break
    fallback=selected is None
    if fallback:
        # A physically impossible input is still representable for the caller's
        # nonblocking export. It is never concealed as a feasible scenic plan.
        mode=structure['stage_mode'];stage_height=math.ceil(.28*expanded)
        positions=[row['original_ink_box'][1] for row in rows]
        solver=dict(solver='Complete original geometry fallback',status='No feasible translation-only separation.',
            whole_native_components_translated_only=True,chart_geometry_scaled=False,glyphs_scaled=False)
    else:
        mode,stage_height,(positions,solver)=selected
    scenic=[0,0,width,stage_height] if mode=='top_hero_bleed' else [0,expanded-stage_height,width,stage_height]
    plans=[]
    for row,y in zip(rows,positions):
        x,old_y,w,h=row['original_ink_box'];box=[x,y,w,h]
        plans.append(dict(row,new_box=box,box=box,translation=[0,y-old_y],scale=1.,
            quiet_box=[max(0,x-14),max(0,y-12),min(width,x+w+14)-max(0,x-14),min(expanded,y+h+12)-max(0,y-12)],
            in_scenic_sky=bool(mode=='top_hero_bleed' and row['component_id']==structure['title_id'])))
    collisions=[]
    for i,a in enumerate(plans):
        for b in plans[i+1:]:
            if _intersection(a['new_box'],b['new_box'])>0:collisions.append([a['component_id'],b['component_id']])
    overflows=[row['component_id'] for row in plans if row['box'][0]<0 or row['box'][1]<0 or row['box'][0]+row['box'][2]>width or row['box'][1]+row['box'][3]>expanded]
    stage_collisions=[row['component_id'] for row in plans if not row['in_scenic_sky'] and _intersection(row['box'],scenic)>0]
    order_violations=[];by_id={row['component_id']:row for row in plans}
    for a,b in before:
        one,two=by_id[a]['box'],by_id[b]['box']
        if one[1]+one[3]>two[1]+.01:order_violations.append([a,b])
    echoes=[[0,0,margin,expanded],[width-margin,0,margin,expanded],[0,0,width,margin],[0,expanded-margin,width,margin]]
    corner_w=min(120,round(width*.1));corner_h=min(120,round(expanded*.06))
    echoes += [[0,0,corner_w,corner_h],[width-corner_w,0,corner_w,corner_h],
               [0,expanded-corner_h,corner_w,corner_h],[width-corner_w,expanded-corner_h,corner_w,corner_h]]
    diagnostics=dict(passed=not(fallback or collisions or overflows or stage_collisions or order_violations),
        passive=True,export_veto=False,collisions=collisions,boundary_overflows=overflows,
        data_components_in_scenic_stage=stage_collisions,reading_order_violations=order_violations,
        original_geometry_fallback=fallback,solver=solver,layout_attempts=attempts,
        width_unchanged=True,height_expansion_fraction=(expanded-height)/height,
        no_chart_or_glyph_scaling=True,all_components_present_once=len({r['component_id'] for r in plans})==len(rows))
    return dict(schema='riskscribe.editorial_spread_layout.v1',width=width,height=expanded,
        original_width=width,original_height=height,stage_mode=mode,scenic_box=scenic,
        scenic_height_fraction=stage_height/expanded,scenic_fraction=stage_height/expanded,scenic_stage_pixels=stage_height,
        structure_features=structure,components=plans,quiet_footprints=[dict(component_id=r['component_id'],box=r['quiet_box'],role=r['role']) for r in plans],
        echo_zones=echoes,echo_zones_clipped_by_reading_footprints=True,outer_margin=margin,
        native_component_gap=gap,source_relations=[list(r) for r in before],diagnostics=diagnostics,
        api_calls=0,manual_per_case_layout_rules=False)


def draw_blueprint(plan,outpath):
    """A zero-letter/number guide: scenic stage, clean paper, margin echoes."""
    width,height=plan['width'],plan['height']
    paper=(246,238,217);quiet=(250,241,217);sky_title=(249,237,203);scenic=(166,195,183);echo=(217,222,192)
    image=Image.new('RGB',(width,height),paper);draw=ImageDraw.Draw(image)
    for x,y,w,h in plan['echo_zones']:draw.rectangle((x,y,x+w-1,y+h-1),fill=echo)
    # This guide carries an exact binary stage allocation separately. Its
    # visible interface is a smooth wash rather than a banner-shaped cut.
    underlying=np.asarray(image).copy()
    x,y,w,h=plan['scenic_box'];draw.rectangle((x,y,x+w-1,y+h-1),fill=scenic)
    pixels=np.asarray(image).copy()
    transition_rows=min(64,h)
    if transition_rows>1:
        for index in range(transition_rows):
            amount=index/(transition_rows-1)
            amount=amount*amount*(3.-2.*amount)
            if plan['stage_mode']=='top_hero_bleed':
                line=y+h-transition_rows+index
                scene_weight=1.-amount
            else:
                line=y+index
                scene_weight=amount
            pixels[line,x:x+w]=np.rint(np.asarray(scenic)*scene_weight+
                underlying[line,x:x+w]*(1.-scene_weight)).astype(np.uint8)
    image=Image.fromarray(pixels);draw=ImageDraw.Draw(image)
    for row in plan['components']:
        x,y,w,h=row['quiet_box']
        draw.rectangle((x,y,x+w-1,y+h-1),fill=sky_title if row['in_scenic_sky'] else quiet)
    outpath=Path(outpath);outpath.parent.mkdir(parents=True,exist_ok=True);image.save(outpath)
    stage=Image.new('L',(width,height),0);stage_draw=ImageDraw.Draw(stage)
    sx,sy,sw,sh=plan['scenic_box'];stage_draw.rectangle((sx,sy,sx+sw-1,sy+sh-1),fill=255)
    stage_path=outpath.with_name('stage_mask.png');stage.save(stage_path)
    # One ramp endpoint is fully scenic, so it belongs to the uninterrupted
    # plateau as well as the transition. At 1584px, 444px remain fully scenic.
    rich_pixels=sh-transition_rows+1
    return dict(path=str(outpath.resolve()),sha256=hashlib.sha256(outpath.read_bytes()).hexdigest(),
        canvas=[width,height],contains_text=False,contains_numbers=False,contains_chart_marks=False,
        colors=dict(paper='#%02X%02X%02X'%paper,quiet_footprint='#%02X%02X%02X'%quiet,
                    title_sky='#%02X%02X%02X'%sky_title,scenic_stage='#%02X%02X%02X'%scenic,
                    perimeter_echo='#%02X%02X%02X'%echo),
        rectangles_are_semantic_footprints_only=True,painted_frames_or_dividers_requested=False,
        scenic_interface_transition_rows=transition_rows,scenic_interface_method='64-row cubic smoothstep inside the allocated stage; exact adjacent paper/echo endpoint',
        uninterrupted_scenic_stage_pixels=rich_pixels,uninterrupted_scenic_fraction=rich_pixels/height,
        minimum_uninterrupted_fraction_satisfied=rich_pixels/height>=.28,
        quiet_footprints_drawn_after_interface_wash=True,
        stage_mask_path=str(stage_path.resolve()),stage_mask_sha256=hashlib.sha256(stage_path.read_bytes()).hexdigest(),
        stage_mask_is_exact_binary_allocation=True,stage_box=list(plan['scenic_box']))


def plan_spread(cache,outdir):
    """Create a layout and guide from one immutable prepared canonical packet."""
    outdir=Path(outdir).resolve();outdir.mkdir(parents=True,exist_ok=True)
    source,_,packet,audit=frozen._source(Path(cache['source_svg']))
    by_id={row['component_id']:row for row in audit}
    rows=[dict(component_id=c.id,role=c.role,original_ink_box=by_id[c.id]['actual_ink_bbox'],
               source_box=list(c.box),native_content_sha256=by_id[c.id]['native_content_sha256']) for c in source.components]
    plan=plan_geometry(source.width,source.height,rows,getattr(source,'layout_relations',()))
    plan.update(source_svg_sha256=source.digest,canonical_content_hash=packet['content_hash'],
        canonical_chart_count=sum(c.role=='chart' for c in source.components),
        canonical_component_count=len(source.components),canonical_title=packet['manifest']['title'])
    plan['blueprint']=draw_blueprint(plan,outdir/'layout_blueprint.png')
    plan['stage_mask']=dict(path=plan['blueprint']['stage_mask_path'],sha256=plan['blueprint']['stage_mask_sha256'],
                            box=list(plan['scenic_box']),binary=True,allocation_includes_open_sky_title=plan['stage_mode']=='top_hero_bleed')
    _save(outdir/'layout_plan.json',plan)
    return plan
