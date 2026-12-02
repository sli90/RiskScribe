"""Generic expanded-spread geometry, protected pixel unions and scenic fades.

All native groups move by translation only. The measured ink bounds already
include chart labels and sources. No case identifier participates in planning.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path


HALO = 28
FADE = 36


def _save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')


def _intersection(a,b):
    return max(0.,min(a[0]+a[2],b[0]+b[2])-max(a[0],b[0]))*max(0.,min(a[1]+a[3],b[1]+b[3])-max(a[1],b[1]))


def _pad(box,padding,width,height):
    x,y,w,h=box
    left,top=max(0,x-padding),max(0,y-padding)
    return [left,top,min(width,x+w+padding)-left,min(height,y+h+padding)-top]


def _structure(width,height,components):
    titles=[r for r in components if r['role']=='title']
    title=max(titles,key=lambda r:r['original_ink_box'][2]*r['original_ink_box'][3]) if titles else None
    title_height=title['original_ink_box'][3]/height if title else 0.
    title_width=title['original_ink_box'][2]/width if title else 0.
    body=[r for r in components if r['role'] not in {'title','source'}]
    narrow=[r for r in body if r['original_ink_box'][2]<.46*width]
    clusters=[]
    for row in sorted(narrow,key=lambda r:r['original_ink_box'][0]+r['original_ink_box'][2]/2):
        center=row['original_ink_box'][0]+row['original_ink_box'][2]/2
        if not clusters or center-clusters[-1]['centers'][-1]>.13*width:
            clusters.append(dict(centers=[center],area=row['original_ink_box'][2]*row['original_ink_box'][3]))
        else:
            clusters[-1]['centers'].append(center)
            clusters[-1]['area']+=row['original_ink_box'][2]*row['original_ink_box'][3]
    column_areas=[c['area'] for c in clusters]
    balanced_three=bool(len(clusters)==3 and min(column_areas)>0 and max(column_areas)/min(column_areas)<=2.15)
    footer_density=sum(r['original_ink_box'][2]*r['original_ink_box'][3] for r in components if r['original_ink_box'][1]>=.78*height)/(width*.22*height)
    # A broad multi-line narrative headline can read over calm sky. Dense
    # footers reinforce that choice; a compact headline retains data above.
    strong=bool(title_height>=.07 and title_width>=.65)
    header_weight=title_height*title_width
    if width>height:
        mode='bottom_anchor_bleed' if balanced_three else 'side_bleed'
    else:
        mode='top_hero_bleed' if strong and header_weight+footer_density*.02>=.046 else 'bottom_anchor_bleed'
    left_density=sum(_intersection(r['original_ink_box'],[0,0,width*.22,height]) for r in body)/(width*.22*height)
    right_density=sum(_intersection(r['original_ink_box'],[width*.78,0,width*.22,height]) for r in body)/(width*.22*height)
    return dict(stage_mode=mode,title_id=title['component_id'] if title else None,
        strong_open_sky_title=strong,title_height_fraction=title_height,title_width_fraction=title_width,
        header_weight=header_weight,footer_density=footer_density,
        spatial_column_count=len(clusters),column_areas=column_areas,balanced_three_columns=balanced_three,
        scene_side='left' if left_density<right_density else 'right',left_edge_density=left_density,
        right_edge_density=right_density,aspect_ratio=width/height,
        preferred_scenic_fraction=.32 if strong else .30,
        decision='Landscape balanced three columns: bottom panorama.' if width>height and balanced_three else
            ('Landscape: add a full-height stage on the less occupied outer edge.' if width>height else
             'Broad narrative header/footer geometry selects calm top sky.' if mode=='top_hero_bleed' else
             'Compact header retains data above a bottom panorama.'))


def _relations(components,declared=()):
    by_id={r['component_id']:r for r in components};before=set()
    for relation in declared:
        if isinstance(relation,(list,tuple)) and len(relation)==3 and relation[0]=='before' and relation[1] in by_id and relation[2] in by_id:
            before.add((relation[1],relation[2]))
    for i,a in enumerate(components):
        ax,ay,aw,ah=a['original_ink_box']
        for b in components[i+1:]:
            bx,by,bw,bh=b['original_ink_box']
            if min(ax+aw,bx+bw)<=max(ax,bx):continue
            if ay+ah<=by:before.add((a['component_id'],b['component_id']))
            elif by+bh<=ay:before.add((b['component_id'],a['component_id']))
    return sorted(before)


def _solve_vertical(width,height,expanded,rows,relations,mode,stage_height,title_id,gap):
    import numpy as np
    from scipy.optimize import linprog
    count=len(rows);index={r['component_id']:i for i,r in enumerate(rows)}
    ti=index.get(title_id) if mode=='top_hero_bleed' else None
    top,bottom=(HALO,expanded-stage_height-HALO) if mode=='bottom_anchor_bleed' else (stage_height+HALO,expanded-HALO)
    body=[r for i,r in enumerate(rows) if i!=ti]
    source_top=min((r['original_ink_box'][1] for r in body),default=0)
    source_bottom=max((r['original_ink_box'][1]+r['original_ink_box'][3] for r in body),default=0)
    shift=0 if mode=='bottom_anchor_bleed' else top+max(0,bottom-top-(source_bottom-source_top))/2-source_top
    targets=[r['original_ink_box'][1]+(0 if i==ti else shift) for i,r in enumerate(rows)]
    bounds=[]
    for i,r in enumerate(rows):
        h=r['original_ink_box'][3]
        if i==ti:
            y=max(HALO,r['original_ink_box'][1]);bounds.append((y,y))
            if y+h+HALO+FADE>stage_height:return None
        else:
            if top+h>bottom:return None
            bounds.append((top,bottom-h))
    bounds += [(0,None)]*count
    matrix=[];limits=[]
    for a,b in relations:
        constraint=np.zeros(2*count);constraint[index[a]]=1;constraint[index[b]]=-1
        matrix.append(constraint);limits.append(-rows[index[a]]['original_ink_box'][3]-gap)
    for i,desired in enumerate(targets):
        one=np.zeros(2*count);one[i]=1;one[count+i]=-1;matrix.append(one);limits.append(desired)
        two=np.zeros(2*count);two[i]=-1;two[count+i]=-1;matrix.append(two);limits.append(-desired)
    result=linprog(np.r_[np.full(count,.00001),np.ones(count)],A_ub=np.asarray(matrix),b_ub=np.asarray(limits),bounds=bounds,method='highs')
    if not result.success:return None
    return [int(round(y)) for y in result.x[:count]],dict(solver='SciPy/HiGHS linear programming',status=result.message,
        objective=float(result.fun),data_y_range=[top,bottom],minimum_target_gap=gap,
        whole_native_components_translated_only=True,chart_geometry_scaled=False,glyphs_scaled=False)


def plan_geometry(width,height,components,relations=()):
    width,height=int(width),int(height)
    rows=[dict(r,original_ink_box=list(map(int,r['original_ink_box']))) for r in components]
    structure=_structure(width,height,rows);before=_relations(rows,relations)
    mode=structure['stage_mode'];attempts=[];fallback=False
    gap=20
    if mode=='side_bleed':
        expanded_width=int(round(width*1.30));expanded_height=height;extra=expanded_width-width
        scene_side=structure['scene_side'];dx=extra if scene_side=='left' else 0
        positions=[(r['original_ink_box'][0]+dx,r['original_ink_box'][1]) for r in rows]
        scenic=[0,0,extra,height] if scene_side=='left' else [width,0,extra,height]
        solver=dict(solver='Translation-only added-width allocation',status='feasible',
            whole_native_components_translated_only=True,chart_geometry_scaled=False,glyphs_scaled=False)
    else:
        expanded_width=width;expanded_height=int(round(height*1.32));scene_side=None
        preferred=structure['preferred_scenic_fraction'];selected=None
        for candidate in (mode,'top_hero_bleed' if mode=='bottom_anchor_bleed' else 'bottom_anchor_bleed'):
            for fraction in sorted((.30,.31,.32),key=lambda f:(abs(f-preferred),-f)):
                stage_height=max(math.ceil(.30*expanded_height),min(math.floor(.32*expanded_height),round(fraction*expanded_height)))
                solved=_solve_vertical(width,height,expanded_height,rows,before,candidate,stage_height,structure['title_id'],gap)
                attempts.append(dict(mode=candidate,scenic_fraction=stage_height/expanded_height,feasible=solved is not None))
                if solved is not None:selected=(candidate,stage_height,solved);break
            if selected:break
        if selected:
            mode,stage_height,(ys,solver)=selected
            positions=[(r['original_ink_box'][0],y) for r,y in zip(rows,ys)]
        else:
            # Preserve every native glyph and chart coordinate even for a
            # physically infeasible input; the diagnostics remain explicit.
            fallback=True;stage_height=math.ceil(.30*expanded_height);mode='bottom_anchor_bleed'
            positions=[(r['original_ink_box'][0],r['original_ink_box'][1]) for r in rows]
            solver=dict(solver='Original geometry nonblocking fallback',status='No feasible translation-only scenic separation',
                whole_native_components_translated_only=True,chart_geometry_scaled=False,glyphs_scaled=False)
        scenic=[0,0,width,stage_height] if mode=='top_hero_bleed' else [0,expanded_height-stage_height,width,stage_height]
    plans=[]
    for row,(x,y) in zip(rows,positions):
        ox,oy,w,h=row['original_ink_box'];box=[x,y,w,h]
        plans.append(dict(row,new_box=box,box=box,translation=[x-ox,y-oy],scale=1.,
            quiet_box=_pad(box,HALO,expanded_width,expanded_height),
            scene_exclusion_box=_pad(box,HALO+FADE,expanded_width,expanded_height),
            in_scenic_sky=bool(mode=='top_hero_bleed' and row['component_id']==structure['title_id'])))
    collisions=[]
    for i,a in enumerate(plans):
        for b in plans[i+1:]:
            if _intersection(a['box'],b['box'])>0:collisions.append([a['component_id'],b['component_id']])
    overflows=[r['component_id'] for r in plans if r['box'][0]<0 or r['box'][1]<0 or r['box'][0]+r['box'][2]>expanded_width or r['box'][1]+r['box'][3]>expanded_height]
    stage_collisions=[r['component_id'] for r in plans if not r['in_scenic_sky'] and _intersection(r['quiet_box'],scenic)>0]
    by_id={r['component_id']:r for r in plans}
    order_violations=[[a,b] for a,b in before if by_id[a]['box'][1]+by_id[a]['box'][3]>by_id[b]['box'][1]+.01]
    margin=HALO
    echoes=[[0,0,margin,expanded_height],[expanded_width-margin,0,margin,expanded_height],
        [0,0,expanded_width,margin],[0,expanded_height-margin,expanded_width,margin]]
    cw,ch=min(120,round(expanded_width*.10)),min(120,round(expanded_height*.08))
    echoes += [[0,0,cw,ch],[expanded_width-cw,0,cw,ch],[0,expanded_height-ch,cw,ch],[expanded_width-cw,expanded_height-ch,cw,ch]]
    diagnostics=dict(passed=not(fallback or collisions or overflows or stage_collisions or order_violations),
        passive=True,export_veto=False,collisions=collisions,boundary_overflows=overflows,
        data_components_in_scenic_stage=stage_collisions,reading_order_violations=order_violations,
        original_geometry_fallback=fallback,solver=solver,layout_attempts=attempts,
        width_unchanged=expanded_width==width,height_expansion_fraction=(expanded_height-height)/height,
        width_expansion_fraction=(expanded_width-width)/width,no_chart_or_glyph_scaling=True,
        all_components_present_once=len({r['component_id'] for r in plans})==len(rows))
    return dict(schema='riskscribe.unified.editorial_layout.v1',width=expanded_width,height=expanded_height,
        original_width=width,original_height=height,stage_mode=mode,scene_side=scene_side,scenic_box=scenic,
        scenic_height_fraction=scenic[3]/expanded_height,scenic_fraction=scenic[2]*scenic[3]/(expanded_width*expanded_height),
        scenic_stage_pixels=scenic[2] if mode=='side_bleed' else scenic[3],structure_features=structure,
        components=plans,quiet_footprints=[dict(component_id=r['component_id'],box=r['quiet_box'],role=r['role']) for r in plans],
        protected_clearance_px=HALO,scenic_soft_fade_px=FADE,
        protected_union_method='Pixel union of individual measured native ink boxes plus 28px; never a bounding envelope',
        scene_exclusion_method='Each measured ink box plus 28px halo plus 36px fade; union only',
        side_stage_fraction_note='Added width is 30% of original, hence 23.0769% of final area.' if mode=='side_bleed' else None,
        echo_zones=echoes,echo_zones_clipped_by_reading_footprints=True,outer_margin=margin,
        native_component_gap=gap,source_relations=[list(r) for r in before],diagnostics=diagnostics,
        api_calls=0,manual_per_case_layout_rules=False)


def draw_blueprint(plan,outpath):
    import numpy as np
    from PIL import Image,ImageDraw
    from scipy.ndimage import distance_transform_edt
    width,height=plan['width'],plan['height']
    paper=(242,237,222);quiet=(246,239,220);scenic=(161,187,178);echo=(219,221,200)
    protected=Image.new('L',(width,height),0);pd=ImageDraw.Draw(protected)
    exclusions=Image.new('L',(width,height),0);ed=ImageDraw.Draw(exclusions)
    native=Image.new('L',(width,height),0);nd=ImageDraw.Draw(native)
    for row in plan['components']:
        for drawer,key in ((pd,'quiet_box'),(ed,'scene_exclusion_box'),(nd,'box')):
            x,y,w,h=row[key];drawer.rectangle((x,y,x+w-1,y+h-1),fill=255)
    stage=Image.new('L',(width,height),0);sd=ImageDraw.Draw(stage)
    x,y,w,h=plan['scenic_box'];sd.rectangle((x,y,x+w-1,y+h-1),fill=255)
    protected_array=np.asarray(protected)>0;stage_array=np.asarray(stage)>0
    distance=distance_transform_edt(~protected_array)
    amount=np.clip(distance/FADE,0,1);amount=amount*amount*(3-2*amount)
    # The exact main-scene exclusion includes every native halo, including a
    # title deliberately placed in the top stage's calm sky.
    main=stage_array & ~(np.asarray(exclusions)>0)
    alpha=amount*stage_array
    if plan['stage_mode']=='bottom_anchor_bleed':
        ramp=np.clip((np.arange(height)[:,None]-y)/FADE,0,1);alpha*=ramp*ramp*(3-2*ramp)
    elif plan['stage_mode']=='top_hero_bleed':
        ramp=np.clip((y+h-1-np.arange(height)[:,None])/FADE,0,1);alpha*=ramp*ramp*(3-2*ramp)
    elif plan['scene_side']=='left':
        ramp=np.clip((x+w-1-np.arange(width)[None,:])/FADE,0,1);alpha*=ramp*ramp*(3-2*ramp)
    else:
        ramp=np.clip((np.arange(width)[None,:]-x)/FADE,0,1);alpha*=ramp*ramp*(3-2*ramp)
    base=Image.new('RGB',(width,height),paper);draw=ImageDraw.Draw(base)
    echo_mask=Image.new('L',(width,height),0);emd=ImageDraw.Draw(echo_mask)
    for ex,ey,ew,eh in plan['echo_zones']:emd.rectangle((ex,ey,ex+ew-1,ey+eh-1),fill=255)
    ea=(np.asarray(echo_mask)>0)&~protected_array&~stage_array
    pixels=np.asarray(base).copy();pixels[ea]=echo
    pixels=np.rint(pixels*(1-alpha[:,:,None])+np.asarray(scenic)*alpha[:,:,None]).astype(np.uint8)
    pixels[protected_array]=quiet
    outpath=Path(outpath);outpath.parent.mkdir(parents=True,exist_ok=True);Image.fromarray(pixels).save(outpath)
    artifacts={}
    masks={'stage_mask':stage,'protected_halo_mask':protected,'native_ink_bounds_mask':native,
        'scene_exclusion_mask':exclusions,'main_scene_mask':Image.fromarray(main.astype('uint8')*255),
        'scenic_fade_mask':Image.fromarray(np.rint(alpha*255).astype('uint8')),
        'echo_mask':Image.fromarray(ea.astype('uint8')*255)}
    for name,mask in masks.items():
        path=outpath.with_name(name+'.png');mask.save(path)
        artifacts[name]=dict(path=str(path.resolve()),sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    return dict(path=str(outpath.resolve()),sha256=hashlib.sha256(outpath.read_bytes()).hexdigest(),canvas=[width,height],
        contains_text=False,contains_numbers=False,contains_chart_marks=False,
        colors=dict(paper='#%02X%02X%02X'%paper,quiet_footprint='#%02X%02X%02X'%quiet,
            scenic_stage='#%02X%02X%02X'%scenic,perimeter_echo='#%02X%02X%02X'%echo),
        rectangles_are_semantic_footprints_only=True,painted_frames_or_dividers_requested=False,
        protected_clearance_px=HALO,scenic_interface_transition_rows=FADE,
        scenic_interface_method='36px cubic smoothstep; all individual native halos excluded before scenic paint',
        stage_mask_path=artifacts['stage_mask']['path'],stage_mask_sha256=artifacts['stage_mask']['sha256'],
        stage_mask_is_exact_binary_allocation=True,stage_box=list(plan['scenic_box']),
        masks=artifacts,quiet_footprints_drawn_after_interface_wash=True,
        actual_main_scene_area_fraction=float(main.mean()),protected_union_area_fraction=float(protected_array.mean()))


def plan_spread(cache,outdir):
    """Read only the already measured canonical packet and save a new plan."""
    import xml.etree.ElementTree as ET
    prepared=Path(cache['prepared_dir']);outdir=Path(outdir).resolve();outdir.mkdir(parents=True,exist_ok=True)
    manifest=json.loads((prepared/'canonical_manifest.json').read_text(encoding='utf-8'))
    layout=json.loads((prepared/'structural_layout.json').read_text(encoding='utf-8'))
    audit=json.loads((prepared/'source_geometry_audit.json').read_text(encoding='utf-8'))['components']
    rows=[dict(component_id=r['component_id'],role=r['role'],original_ink_box=r['actual_ink_bbox'],
        source_box=list(r['box']),native_content_sha256=r['native_content_sha256']) for r in audit]
    # Canonical manifest relations are semantic ordering hints; same-column
    # measured source order remains authoritative for physical collisions.
    declared=manifest.get('relationships',[])
    plan=plan_geometry(manifest['canvas']['width'],manifest['canvas']['height'],rows,declared)
    source_svg=Path(cache['source_svg'])
    packet=None
    for node in ET.parse(source_svg).getroot().iter():
        if node.tag.rsplit('}',1)[-1]=='metadata' and node.get('id')=='riskscribe-manifest':
            packet=json.loads(node.text);break
    plan.update(source_svg_sha256=hashlib.sha256(source_svg.read_bytes()).hexdigest(),
        canonical_content_hash=packet['content_hash'] if packet else layout['content_sha256'],
        canonical_chart_count=sum(r['role']=='chart' for r in rows),canonical_component_count=len(rows),
        canonical_title=manifest['title'])
    plan['blueprint']=draw_blueprint(plan,outdir/'layout_blueprint.png')
    plan['stage_mask']=dict(path=plan['blueprint']['stage_mask_path'],sha256=plan['blueprint']['stage_mask_sha256'],
        box=plan['scenic_box'],binary=True,allocation_includes_open_sky_title=plan['stage_mode']=='top_hero_bleed')
    _save(outdir/'layout_plan.json',plan)
    return plan
