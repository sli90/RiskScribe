"""Measured native reflow into observed painted surfaces; artwork is read-only."""
from __future__ import annotations
from collections import Counter
from copy import deepcopy
import base64
import io
import math
import numpy as np
from PIL import Image
import engine as e


def relaxed_policy(policy):
    if policy.get('minimum_font_relaxation',0):raise ValueError('The single 10% font fallback cannot be compounded.')
    result=deepcopy(policy)
    result['font_minimums']={key:value*.9 for key,value in policy['font_minimums'].items()}
    result['line_height']=max(1.,policy['line_height']*.9)
    result['font_preferred']['chart']=policy['font_preferred']['chart']*.9
    result['minimum_font_relaxation']=.10
    return result


def _rgb(value):return np.array([int(value[i:i+2],16) for i in (1,3,5)],dtype=float)


def _apply_native_text_ink(group,ink):
    """Use the existing text/fixed-ink rules without recoloring inherited marks."""
    inherited_fill=group.get('fill')
    e.apply_ink(group,ink)
    if e.tag(group) not in ('text','tspan'):
        if inherited_fill is None:group.attrib.pop('fill',None)
        else:group.set('fill',inherited_fill)


def _blend(background,rgba,normal=False):
    back=np.asarray(background,dtype=float);front=np.asarray(rgba,dtype=float)
    alpha=front[...,3:4]/255
    paint=front[...,:3] if normal else back*front[...,:3]/255
    return np.clip(np.rint(back*(1-alpha)+paint*alpha),0,255).astype('uint8')


def _palette_defaults(palette):
    if palette:return palette
    return dict(ink_hex='#172024',light_text_hex='#F9F5EB',accent_hex='#254D50',paper_hex='#F4F1E7')


def chart_palette(palette,count=16):
    """Distinct, contrast-safe categories derived from observed paint pigments."""
    result=deepcopy(palette);paper=_rgb(palette['paper_hex']);ink=_rgb(palette['ink_hex'])
    colors=palette.get('observed_colors',[]);seeds=[palette['accent_hex']]
    seeds.extend(c['hex'] if isinstance(c,dict) else c for c in colors)
    candidates=[];traces=[]
    for color in seeds:
        if not color:continue
        source=_rgb(color)
        for amount in (0.,.2,.4,.6,.8):
            rgb=np.rint(source*(1-amount)+ink*amount).astype(int)
            printed=paper*rgb/255;ratio=(float(e.light(paper))+.05)/(float(e.light(printed))+.05)
            value='#%02X%02X%02X'%tuple(rgb)
            if ratio>=3.2 and value not in candidates:
                candidates.append(value);traces.append(dict(color=value,observed_seed=color,ink_mix_fraction=amount))
    if not candidates:raise ValueError('No observed pigment can provide quantitative contrast.')
    selected=[candidates[0]]
    while len(selected)<min(count,len(candidates)):
        available=[v for v in candidates if v not in selected]
        selected.append(max(available,key=lambda c:min(float(np.linalg.norm(_rgb(c)-_rgb(s))) for s in selected)))
    result.update(category_colors=selected,category_palette_evidence=[t for c in selected for t in traces if t['color']==c])
    return result


def _measure(c,width,height,scale,source,policy,palette,paragraph_gap=None):
    if paragraph_gap is not None and (not isinstance(paragraph_gap,(int,float)) or isinstance(paragraph_gap,bool) or
                                     not math.isfinite(paragraph_gap) or paragraph_gap<2):
        raise ValueError('An optimized paragraph gap must be finite and at least two pixels.')
    if c.chart:
        from canonical_charts import render
        group,audit=render(c,int(width),int(height),policy,palette)
        if not audit.get('passed',True):raise ValueError('Canonical chart measurement failed: '+str(audit))
        return group,int(height),policy['font_minimums']['chart']
    if c.role=='media':return e.native_block(c,width,source,policy)
    measured_policy=deepcopy(policy)
    measured_policy['font_minimums']={key:math.ceil(value) for key,value in policy['font_minimums'].items()}
    if paragraph_gap is not None:measured_policy['paragraph_gap']=paragraph_gap
    return e.text_block(c,width,measured_policy,scale)


def _heights(c,width,limit):
    if not c.chart:return [int(limit)]
    native=max(1,c.box[3])/max(1,c.box[2])
    return sorted({int(v) for v in (width*native,width/1.8,width/1.35,limit) if 100<=v<=limit},reverse=True)


def _outside(group,width,height):
    pad=24;page=e.canvas(width+2*pad,height+2*pad)
    shifted=e.el('g',{'transform':f'translate({pad} {pad})'});shifted.append(deepcopy(group));page.append(shifted)
    box=e.raster(page,width+2*pad,height+2*pad).getchannel('A').getbbox()
    return bool(box and (box[0]<pad or box[1]<pad or box[2]>width+pad or box[3]>height+pad))


def preflight(source,policy):
    variants=[];errors={};palette=_palette_defaults(None)
    for c in source.components:
        env=e.envelope(c,source,policy);available=math.floor(env[2])-4;options=[];seen=set()
        widths=sorted({int(min(available,v)) for v in (c.box[2],available*.55,available*.75,available) if min(available,v)>=60})
        for width in widths:
            for height in _heights(c,width,math.floor(env[3])-4):
                for scale in ([1.] if c.chart or c.role=='media' else policy['font_scales']):
                    try:result=_measure(c,width,height,scale,source,policy,palette)
                    except (ValueError,KeyError) as error:
                        errors.setdefault(c.id,[])
                        if str(error) not in errors[c.id]:errors[c.id].append(str(error)[:400])
                        continue
                    if result is None:continue
                    group,used_height,size=result
                    if used_height>env[3]-4 or _outside(group,width,used_height):continue
                    key=(width,used_height,round(size,2))
                    if key in seen:continue
                    seen.add(key)
                    score=max(0,1-scale)*.15+abs(width-c.box[2])/source.width*.1
                    options.append(dict(width=width,height=used_height,size=size,scale=scale,score=score,svg=e.raw(group).decode(),ink=palette['ink_hex']))
        variants.append(options)
    audit,plan=e.solve(source,variants,policy)
    audit.update(measured_canonical_chart_reflow=True,measurement_errors=errors,
        complete_native_content_budget=True,source_content_dropped=False)
    return audit,plan


def compose(source,plan,artwork=None):
    """Native SVG groups blend as complete components, preserving chart knockouts."""
    root=e.canvas(source.width,source.height);root.set('style','isolation:isolate')
    if artwork is None:
        root.append(e.el('rect',dict(width=source.width,height=source.height,fill='#F4F1E7')))
    else:
        stream=io.BytesIO();artwork.convert('RGB').save(stream,format='PNG')
        root.append(e.el('image',dict(width=source.width,height=source.height,href='data:image/png;base64,'+base64.b64encode(stream.getvalue()).decode())))
    owner=e.el('g',{'id':'native-verified-content'});by_id={c.id:c for c in source.components}
    for row in plan:
        component=by_id[row['component_id']];group=e.ET.fromstring(row['svg'])
        _apply_native_text_ink(group,row.get('ink','#172024'))
        group.set('transform',f"translate({row['box'][0]} {row['box'][1]})")
        normal=artwork is None or component.role in ('kpi','media')
        group.set('style','mix-blend-mode:'+('normal' if normal else 'multiply'))
        group.set('data-native-blend','normal' if normal else 'multiply')
        owner.append(group)
    root.append(owner);return root


def raster_composite(source,plan,artwork):
    result=np.asarray(artwork.convert('RGB')).copy();by_id={c.id:c for c in source.components}
    for row in plan:
        group=e.ET.fromstring(row['svg']);_apply_native_text_ink(group,row['ink'])
        group.set('transform',f"translate({row['box'][0]} {row['box'][1]})")
        rgba=e.raster(e.canvas_with(group,source.width,source.height),source.width,source.height)
        result=_blend(result,rgba,by_id[row['component_id']].role in ('kpi','media'))
    return Image.fromarray(result)


def _probe(group,crop,normal,policy):
    width,height=crop.size
    foreground=e.raster(e.canvas_with(group,width,height),width,height)
    ground=e.raster(e.canvas_with(e.no_text(group),width,height),width,height)
    texts=e.raster(e.canvas_with(e.text_only(group),width,height),width,height)
    selected=np.asarray(texts.getchannel('A'))>=245
    actual=_blend(crop,foreground,normal);under=_blend(crop,ground,normal)
    if selected.any():
        fg=e.light(actual[selected]);bg=e.light(under[selected]);ratios=(np.maximum(fg,bg)+.05)/(np.minimum(fg,bg)+.05)
        fraction=float(np.mean(ratios>=policy['contrast_ratio']));minimum=float(ratios.min())
    else:
        declared=any(e.tag(n)=='text' and e.norm(''.join(n.itertext())) for n in group.iter())
        fraction=0. if declared else 1.;minimum=None
    return dict(passed=fraction>=policy['contrast_fraction'],text_contrast_fraction=fraction,
        minimum_text_contrast=minimum,sampled_opaque_native_text_pixels=int(selected.sum()),
        source_text_antialias_fringe_treated_as_specified_ink=False)


def _probe_native_ink(group,crop,component,source_ink,policy):
    """Keep the observed native ink unless its actual rendered contrast fails.

    Endpoints are contrast arithmetic, not a substitute artistic palette. Only
    nonfixed native text is recolored; quantitative marks and artwork are not.
    Fractions always derive from the original observed ink, never accumulate.
    """
    normal=component.role in ('kpi','media');_apply_native_text_ink(group,source_ink)
    original=_probe(group,crop,normal,policy)
    trace=dict(source_ink=source_ink,chosen_ink=source_ink,adjustment_fraction=0.,
        contrast_endpoint=None,applied=False,original_probe=original,attempts=[],
        artwork_modified=False,fonts_modified=False,fixed_chart_ink_modified=False)
    if original['passed'] or component.role=='media':return group,original,source_ink,trace
    endpoint=255 if component.role=='kpi' else 0;seed=_rgb(source_ink);seen={source_ink.upper()}
    for fraction in (.25,.5,1.):
        rgb=np.rint(seed*(1-fraction)+endpoint*fraction).astype(int)
        ink='#%02X%02X%02X'%tuple(rgb)
        if ink in seen:continue
        seen.add(ink);refined=deepcopy(group);_apply_native_text_ink(refined,ink)
        check=_probe(refined,crop,normal,policy)
        trace['attempts'].append(dict(ink=ink,fraction=fraction,probe=check))
        if check['passed']:
            trace.update(chosen_ink=ink,adjustment_fraction=fraction,contrast_endpoint=endpoint,applied=True)
            return refined,check,ink,trace
    trace['contrast_endpoint']=endpoint
    return group,original,source_ink,trace


def _chart_plot_capacity(group,native_width,native_height,surface_box):
    """Prefer real readable plot area over small anchor-motion savings."""
    method='declared_native_plot_bounds'
    try:
        width,height=(float(group.get('data-plot-'+key)) for key in ('width','height'))
        if not all(math.isfinite(value) and value>0 for value in (width,height)):raise ValueError('Invalid plot bounds.')
    except (ValueError,TypeError):
        width,height=float(native_width),float(native_height);method='complete_native_chart_bounds_fallback'
    area=width*height;surface_area=float(surface_box[2])*float(surface_box[3])
    fraction=min(1.,area/surface_area)
    return dict(actual_plot_area=area,observed_surface_area=surface_area,plot_surface_fraction=fraction,
        score_penalty=.2*(1-fraction),objective_weight=.2,measurement=method,
        legend_and_label_capacity_still_required=True)


def _mark_checks(group,crop,policy):
    parents={child:parent for parent in group.iter() for child in parent};checks=[]
    for mark in group.iter():
        index=mark.get('data-canonical-record-index')
        if index is None:continue
        page=e.isolate(group,parents.get(mark,group),mark)
        page.set('width',str(crop.width));page.set('height',str(crop.height));page.set('viewBox',f'0 0 {crop.width} {crop.height}')
        rgba=e.raster(page,crop.width,crop.height);pixels=np.asarray(rgba)
        selected=(pixels[...,3]>=245)&(np.max(np.abs(pixels[...,:3].astype(float)-_rgb(mark.get('fill'))),axis=2)<=2)
        if selected.any():
            fg=e.light(_blend(crop,rgba)[selected]);bg=e.light(np.asarray(crop)[selected])
            ratio=(np.maximum(fg,bg)+.05)/(np.minimum(fg,bg)+.05);fraction=float(np.mean(ratio>=3.))
        else:fraction=0.
        checks.append(dict(record_index=index,sampled_native_mark_pixels=int(selected.sum()),
            contrast_fraction=fraction,minimum_required_contrast=3.,passed=fraction>=policy['contrast_fraction']))
    return checks


def retain_candidates(options,limit):
    """Keep measured alternatives before spending the budget on more positions.

    All rows have already passed native geometry/contrast checks. Round-robin
    counts preserve font treatments, widths, heights/inks and source surfaces;
    spatial bins diversify the remaining positions. This only prunes rows and
    returns their original objects. It cannot change a candidate or constraint.
    """
    if isinstance(limit,bool) or not isinstance(limit,int) or limit<0:
        raise ValueError('The candidate limit must be a nonnegative integer.')
    if not limit:return []

    def number(row,key,default=0.):
        value=float(row.get(key,default))
        if not math.isfinite(value):raise ValueError('Candidate '+key+' must be finite.')
        return round(value,6)

    def surface(row):
        identity=row.get('surface_id',row.get('source_surface_index'))
        if identity is not None:return ('id',str(identity))
        return ('box',tuple(round(float(v),6) for v in row.get('surface_box',[])))

    def order(row):
        return (number(row,'score'),number(row,'x'),number(row,'y'),number(row,'width'),
            number(row,'height'),number(row,'size'),number(row,'scale',1.),str(row.get('ink','')),
            str(row.get('surface_polarity',row.get('polarity',''))),repr(surface(row)))

    unique=[];seen=set()
    for row in sorted(options,key=order):
        # The same native ink at the same coordinates is one solver choice,
        # even when overlapping surface hints generated it more than once.
        identity=tuple(number(row,k) for k in ('x','y','width','height','size','scale'))+(row.get('ink'),
            row.get('surface_polarity',row.get('polarity')),row.get('svg'))
        if identity in seen:continue
        seen.add(identity);unique.append(row)

    strata={}
    for row in unique:
        font=(number(row,'size'),number(row,'scale',1.))
        width=(font,number(row,'width'))
        shape=(width,number(row,'height'),str(row.get('ink','')),
               str(row.get('surface_polarity',row.get('polarity',''))))
        full=(shape,surface(row))
        material=(shape[-2],shape[-1],surface(row))
        strata.setdefault(full,dict(font=font,width=width,shape=shape,material=material,rows=[]))['rows'].append(row)

    queues=[]
    for full,entry in strata.items():
        bins={}
        for row in entry['rows']:
            # A bin scales with the measured variant rather than canvas size.
            key=(math.floor(number(row,'x')/max(4.,number(row,'width')*.2)),
                 math.floor(number(row,'y')/max(4.,number(row,'height')*.2)))
            bins.setdefault(key,[]).append(row)
        # One representative from each location before additional neighbors.
        positions=[];depth=0
        while True:
            layer=[rows[depth] for rows in bins.values() if len(rows)>depth]
            if not layer:break
            positions.extend(sorted(layer,key=order));depth+=1
        queues.append({**entry,'full':full,'rows':positions,'index':0})

    font_counts=Counter();width_counts=Counter();shape_counts=Counter();material_counts=Counter();surface_counts=Counter()
    kept=[]
    while len(kept)<limit:
        available=[queue for queue in queues if queue['index']<len(queue['rows'])]
        if not available:break
        chosen=min(available,key=lambda queue:(font_counts[queue['font']],width_counts[queue['width']],
            shape_counts[queue['shape']],material_counts[queue['material']],
            surface_counts[queue['full']],order(queue['rows'][queue['index']])))
        row=chosen['rows'][chosen['index']];chosen['index']+=1;kept.append(row)
        font_counts[chosen['font']]+=1;width_counts[chosen['width']]+=1
        shape_counts[chosen['shape']]+=1;surface_counts[chosen['full']]+=1
        material_counts[chosen['material']]+=1
    return kept


def renderer_minimum_dimensions(component):
    """Query declared renderer floors; variable label capacity is still measured.

    The canonical line/bubble adapter rejects dimensions below 360 by 260.
    Bar and treemap capacity depends on complete real labels/record counts,
    so no guessed fixed minimum replaces their actual measurement.
    """
    if component.chart:
        from canonical_charts import minimum_surface_dimensions
        return minimum_surface_dimensions(component.chart.get('kind'))
    return 60,1


def select_surface_candidates(candidates,polarity,limit=8,minimum_width=64,minimum_height=5):
    """Keep capacity and shape diversity within the existing fitting budget.

    The largest area, widest, tallest and best-ranked observations survive
    before additional geometry/spatial alternatives. Every result is an
    unchanged detected surface; dimensions too small for even one fitter
    variant are discarded before they can consume this budget.
    """
    if isinstance(limit,bool) or not isinstance(limit,int) or limit<0:
        raise ValueError('The surface limit must be a nonnegative integer.')
    if not limit:return []
    def order(row):return (float(row['score']),tuple(row['box']),str(row.get('ink_hex')))
    eligible=[];seen=set()
    for row in sorted((r for r in candidates if r['polarity']==polarity),key=order):
        x,y,w,h=map(float,row['box'])
        if not all(math.isfinite(v) for v in (x,y,w,h,float(row['score']))):
            raise ValueError('Detected surface geometry and score must be finite.')
        if w<minimum_width or h<minimum_height or row.get('ink_hex') is None:continue
        key=(tuple(row['box']),row['ink_hex'])
        if key not in seen:seen.add(key);eligible.append(row)
    if len(eligible)<=limit:return eligible
    selected=[]
    def add(row):
        if not any(row is other for other in selected) and len(selected)<limit:selected.append(row)
    # Area first also makes a one-surface budget useful when the best-ranked
    # observation is a narrow near-anchor sliver.
    add(min(eligible,key=lambda r:(-r['box'][2]*r['box'][3],order(r))))
    add(eligible[0])
    add(min(eligible,key=lambda r:(-r['box'][2],-r['box'][2]*r['box'][3],order(r))))
    add(min(eligible,key=lambda r:(-r['box'][3],-r['box'][2]*r['box'][3],order(r))))
    values=np.array([[math.log(row['box'][2]),math.log(row['box'][3]),
        row['box'][0]+row['box'][2]/2,row['box'][1]+row['box'][3]/2] for row in eligible],dtype=float)
    spans=np.ptp(values,axis=0);spans[spans<1e-9]=1.
    features=(values-values.min(0))/spans
    # Width/height differences matter more than moving an equivalent material.
    features*=np.array([1.,1.,.5,.5])
    index_by_id={id(row):i for i,row in enumerate(eligible)}
    while len(selected)<limit:
        indices=[index_by_id[id(row)] for row in selected]
        choices=[row for row in eligible if not any(row is used for used in selected)]
        add(min(choices,key=lambda row:(-float(np.min(np.sum((features[index_by_id[id(row)]]-features[indices])**2,axis=1))),
            -row['box'][2]*row['box'][3],order(row))))
    return selected


def fit_surfaces(source,policy,artwork,blueprint,detection):
    palette=chart_palette(detection['palette']);anchors={r['component_id']:r['box'] for r in blueprint}
    errors={};cache={};maximum=policy.get('surface_fit_candidate_limit',72);surface_selection={};options_by_id={}
    ink_search=dict(attempted_positions=0,recovered_positions=0,failed_positions_after_endpoint=0,
        seed_preferred_when_passing=True,adjustment_fractions=[.25,.5,1.],mathematical_endpoints_only=True,
        informative_media_refinement=False,artwork_modified=False,chart_marks_modified=False)
    def screen(c,surfaces,options):
        expected='dark' if c.role=='kpi' else 'light';minimum_width,minimum_height=renderer_minimum_dimensions(c)
        original_indices={id(surface):index for index,surface in enumerate(detection['components'][c.id]['candidates'])}
        gaps=[None,2.] if not c.chart and c.role!='media' and len(c.paragraphs)>1 and policy['paragraph_gap']>2 else [None]
        for surface in surfaces:
            surface_index=original_indices[id(surface)]
            sx,sy,sw,sh=map(int,surface['box']);ink=surface['ink_hex']
            if ink is None:continue
            widths=sorted({int(v) for v in (sw-4,min(sw-4,anchors[c.id][2]),(sw-4)*.85) if v>=60},reverse=True)
            for width in widths:
                for height in _heights(c,width,sh-4):
                    if height<minimum_height:continue
                    scales=[1.] if c.chart or c.role=='media' else policy['font_scales']
                    for scale,paragraph_gap in ((scale,gap) for scale in scales for gap in gaps):
                        key=(c.id,width,height,scale,ink,paragraph_gap)
                        if key not in cache:
                            try:cache[key]=_measure(c,width,height,scale,source,policy,palette,paragraph_gap=paragraph_gap)
                            except (ValueError,KeyError) as error:
                                cache[key]=None;errors.setdefault(c.id,[])
                                if str(error) not in errors[c.id]:errors[c.id].append(str(error)[:400])
                        measured=cache[key]
                        if measured is None:continue
                        group,used_height,size=measured
                        if used_height>sh-4:continue
                        group=deepcopy(group);_apply_native_text_ink(group,ink)
                        if _outside(group,width,used_height):continue
                        ax,ay,_,_=anchors[c.id]
                        positions={(sx+2,sy+2),(sx+sw-width-2,sy+sh-used_height-2),
                            (min(max(round(ax),sx+2),sx+sw-width-2),min(max(round(ay),sy+2),sy+sh-used_height-2)),
                            (sx+(sw-width)//2,sy+(sh-used_height)//2)}
                        for x,y in positions:
                            if x<sx or y<sy or x+width>sx+sw or y+used_height>sy+sh:continue
                            native_group,check,native_ink,ink_sync=_probe_native_ink(group,artwork.crop((x,y,x+width,y+used_height)),c,ink,policy)
                            if ink_sync['attempts']:
                                ink_search['attempted_positions']+=1
                                if ink_sync['applied']:ink_search['recovered_positions']+=1
                                else:ink_search['failed_positions_after_endpoint']+=1
                            if not check['passed']:continue
                            motion=((x-ax)/source.width)**2+((y-ay)/source.height)**2
                            plot_capacity=_chart_plot_capacity(native_group,width,used_height,surface['box']) if c.chart else None
                            score=surface['score']+motion*.5+max(0,1-scale)*.2+(.005 if paragraph_gap is not None else 0.)+ink_sync['adjustment_fraction']*.01
                            if plot_capacity:score+=plot_capacity['score_penalty']
                            options.append(dict(x=x,y=y,width=width,height=used_height,size=size,scale=scale,ink=native_ink,score=score,
                                svg=e.raw(native_group).decode(),surface_box=surface['box'],surface_polarity=expected,
                                source_surface_index=surface_index,contrast=check['text_contrast_fraction'],
                                paragraph_gap=policy['paragraph_gap'] if paragraph_gap is None else paragraph_gap,
                                paragraph_spacing_variant='original' if paragraph_gap is None else 'compact',
                                source_ink=ink,ink_adjustment_fraction=ink_sync['adjustment_fraction'],native_ink_contrast_sync=ink_sync,
                                chart_plot_capacity=plot_capacity))
    variants=[]
    for c in source.components:
        row=detection['components'][c.id];expected='dark' if c.role=='kpi' else 'light'
        minimum_width,minimum_height=renderer_minimum_dimensions(c)
        surfaces=select_surface_candidates(row['candidates'],expected,policy.get('surface_fit_rectangles',8),
            minimum_width=minimum_width+4,minimum_height=minimum_height+4)
        original_indices={id(surface):index for index,surface in enumerate(row['candidates'])}
        surface_selection[c.id]=dict(observed_matching_polarity=sum(s['polarity']==expected for s in row['candidates']),
            selected_count=len(surfaces),selected_detection_indices=[original_indices[id(s)] for s in surfaces],
            selected_boxes=[s['box'] for s in surfaces],capacity_and_shape_diversity=True,
            renderer_minimum_dimensions=[minimum_width,minimum_height],surface_inset_per_side=2,
            maximum_surface_budget=policy.get('surface_fit_rectangles',8),native_fit_not_yet_claimed=True)
        options=[];screen(c,surfaces,options);options_by_id[c.id]=options
        variants.append(retain_candidates(options,maximum))
    audit,plan=e.solve(source,variants,policy,positions=True,preferred=anchors)
    initial=dict(status=audit['status'],reason=audit.get('reason'),component=audit.get('component'),
        solver_status=audit.get('solver_status'),message=audit.get('message'),
        component_candidate_counts={c.id:len(options) for c,options in zip(source.components,variants)})
    broader=dict(attempted=False,trigger=None,additional_screened_surfaces={},initial_measurement_cache_entries=len(cache),
        policy_unchanged=True,font_floors_unchanged=True,contrast_thresholds_unchanged=True,
        structural_constraints_unchanged=True,validated_candidate_limit=maximum,model_calls=0)
    if plan is None:
        broader['trigger']='initial_native_candidates_missing' if audit.get('reason')=='no_measured_candidates' else 'initial_global_surface_fit_infeasible'
        for c in source.components:
            row=detection['components'][c.id];expected='dark' if c.role=='kpi' else 'light'
            selected=set(surface_selection[c.id]['selected_detection_indices'])
            minimum_width,minimum_height=renderer_minimum_dimensions(c)
            extra=[surface for index,surface in enumerate(row['candidates']) if index not in selected and surface['polarity']==expected
                   and surface['box'][2]>=minimum_width+4 and surface['box'][3]>=minimum_height+4]
            indices={id(surface):index for index,surface in enumerate(row['candidates'])}
            broader['additional_screened_surfaces'][c.id]=[indices[id(surface)] for surface in extra]
            surface_selection[c.id]['full_inventory_screened_detection_indices']=sorted(selected|{indices[id(surface)] for surface in extra})
            surface_selection[c.id]['full_inventory_screened_count']=len(selected)+len(extra)
            if extra:screen(c,extra,options_by_id[c.id]);broader['attempted']=True
        if broader['attempted']:
            variants=[retain_candidates(options_by_id[c.id],maximum) for c in source.components]
            audit,plan=e.solve(source,variants,policy,positions=True,preferred=anchors)
    broader.update(final_measurement_cache_entries=len(cache),
        final_component_candidate_counts={c.id:len(options) for c,options in zip(source.components,variants)},
        recovered_feasible_plan=bool(broader['attempted'] and plan is not None))
    placement=dict(attempted=False,model_calls=0,solve_calls=0,policy_unchanged=True,
        observed_surfaces_unchanged=True,font_floors_unchanged=True,actual_native_checks=[],recovered_feasible_plan=False)
    if plan is None and all(variants):
        placement.update(attempted=True,solve_calls=1,discrete_fit_status=audit['status'],
            integer_coordinates=True,selector_conditioned_observed_surface_bounds=True)
        audit,proposal=e.solve(source,variants,policy,positions=False,preferred=anchors,observed_surfaces=True)
        if proposal is not None:
            accepted=True
            for c,row in zip(source.components,proposal):
                raw_box=row['box'];x,y,width,height=[int(round(value)) for value in raw_box]
                sx,sy,sw,sh=row['surface_box'];env=e.envelope(c,source,policy)
                bounds=all(abs(value-round(value))<1e-5 for value in raw_box)
                bounds=bool(bounds and x>=sx+2-1e-5 and y>=sy+2-1e-5 and x+width<=sx+sw-2+1e-5 and y+height<=sy+sh-2+1e-5
                    and x>=env[0]-1e-5 and y>=env[1]-1e-5 and x+width<=env[0]+env[2]+1e-5 and y+height<=env[1]+env[3]+1e-5)
                group=e.ET.fromstring(row['svg']);_apply_native_text_ink(group,row['ink'])
                outside=_outside(group,width,height)
                if bounds and not outside:
                    group,check,native_ink,ink_sync=_probe_native_ink(group,artwork.crop((x,y,x+width,y+height)),c,row.get('source_ink',row['ink']),policy)
                    if ink_sync['attempts']:
                        ink_search['attempted_positions']+=1
                        if ink_sync['applied']:ink_search['recovered_positions']+=1
                        else:ink_search['failed_positions_after_endpoint']+=1
                    row.update(ink=native_ink,svg=e.raw(group).decode(),source_ink=ink_sync['source_ink'],
                        ink_adjustment_fraction=ink_sync['adjustment_fraction'],native_ink_contrast_sync=ink_sync)
                else:check=dict(passed=False)
                marks=_mark_checks(group,artwork.crop((x,y,x+width,y+height)),policy) if c.chart and bounds and not outside else []
                passed=bool(bounds and not outside and check['passed'] and all(mark['passed'] for mark in marks))
                placement['actual_native_checks'].append(dict(component_id=c.id,box=[x,y,width,height],surface_bounds_passed=bounds,
                    native_ink_inside_box=not outside,text_contrast=check,mark_contrast=marks,passed=passed))
                accepted&=passed;row.update(x=x,y=y,box=[x,y,width,height])
            relationships=all(e.valid_pair(source.components[a],proposal[a]['box'],source.components[b],proposal[b]['box'],policy['component_gap']-.1)
                for a in range(len(proposal)) for b in range(a+1,len(proposal)))
            placement['rounded_geometry_relationships_passed']=relationships
            if accepted and relationships:plan=proposal;placement['recovered_feasible_plan']=True
            else:
                audit.update(status='infeasible',reason='integer_surface_placement_failed_actual_native_checks',
                    message='Observed-surface integer packing did not pass the unchanged actual native-pixel checks.')
    audit.update(surface_detection_authoritative=True,artwork_modified=False,paper_restore_used=False,sampled_palette=palette,
        surface_selection=surface_selection,measurement_errors=errors,minimum_font_relaxation=policy.get('minimum_font_relaxation',0.),
        initial_surface_fit=initial,full_inventory_cpu_retry=broader,observed_surface_integer_placement_retry=placement,native_ink_contrast_search=ink_search,
        paragraph_spacing_search=dict(original_gap=policy['paragraph_gap'],compact_gap=2,
            minimum_gap=2,font_sizes_unchanged=True,line_height_unchanged=True,policy_unchanged=True,
            selected={row['component_id']:row['paragraph_gap'] for row in plan} if plan is not None else {}),
        chart_plot_capacity_objective=dict(weight=.2,actual_native_plot_bounds_preferred=True,
            fallback='complete native chart bounds only when plot bounds are unavailable',constraints_unchanged=True))
    return audit,plan


def validate(source,plan,policy,artwork=None,detection=None):
    """Independently remeasure wording, canonical charts, boundaries and collisions."""
    from canonical_charts import verify
    expected_ids=[c.id for c in source.components];actual_ids=[r['component_id'] for r in plan]
    issues=[];components=[];chart_checks=[];all_text=[];all_expected=[];native_hashes=[]
    if actual_ids!=expected_ids:issues.append('Component inventory or canonical reading order changed.')
    for c,row in zip(source.components,plan):
        group=e.ET.fromstring(row['svg']);_apply_native_text_ink(group,row.get('ink','#172024'))
        width,height=round(row['box'][2]),round(row['box'][3]);x,y=row['box'][:2]
        words=[e.norm(''.join(n.itertext())) for n in group.iter() if n.get('data-source-text-id')]
        expected=[p['text'] for p in c.paragraphs] if not c.chart else []
        if not c.chart:
            all_expected.extend(expected);all_text.extend(words)
            if words!=expected:issues.append('Exact prose wording/order changed: '+c.id)
        else:
            check=verify(c,group);chart_checks.append(dict(component_id=c.id,**check))
            if not check['passed']:issues.append('Canonical chart verification failed: '+c.id)
        if _outside(group,width,height):issues.append('Native ink overflows its measured box: '+c.id)
        env=e.envelope(c,source,policy)
        if x<env[0]-.01 or y<env[1]-.01 or x+width>env[0]+env[2]+.01 or y+height>env[1]+env[3]+.01:
            issues.append('Component leaves its structural envelope: '+c.id)
        surface=row.get('surface_box')
        if surface and (x<surface[0] or y<surface[1] or x+width>surface[0]+surface[2] or y+height>surface[1]+surface[3]):
            issues.append('Component leaves its observed painted surface: '+c.id)
        sizes=e.native_font_sizes(e.raw(e.canvas_with(group,width,height)),width,height)
        floor=policy['font_minimums']['chart' if c.chart else 'title' if c.role=='title' else 'source' if c.role=='source' else 'body']
        if c.role=='kpi':
            numeric=next((p['id'] for p in c.paragraphs if e.re.match(r'^[+-]?\d[\d,.]*(?:\s|%|[A-Za-z]|$)',p['text']) and len(p['text'].split())<=5),c.paragraphs[0]['id'])
            for node in group.iter():
                if node.get('data-source-text-id')==numeric and float(node.get('font-size','0'))<policy['font_minimums']['kpi']-.01:
                    issues.append('Hero statistic font falls below the declared minimum: '+c.id)
        if sizes and min(sizes)<floor-.01:issues.append('Native font falls below the declared minimum: '+c.id)
        check=_probe(group,artwork.crop((round(x),round(y),round(x)+width,round(y)+height)),c.role in ('kpi','media'),policy) if artwork is not None else dict(passed=True,not_run_before_artwork=True)
        if not check['passed']:issues.append('Actual native contrast fails: '+c.id)
        mark_checks=_mark_checks(group,artwork.crop((round(x),round(y),round(x)+width,round(y)+height)),policy) if c.chart and artwork is not None else []
        if any(not m['passed'] for m in mark_checks):issues.append('Actual quantitative mark contrast fails: '+c.id)
        components.append(dict(component_id=c.id,role=c.role,box=row['box'],text_check=check,
            minimum_rendered_font=min(sizes) if sizes else None,minimum_allowed_font=floor,
            source_surface_box=surface,ink=row.get('ink'),normal_alpha=c.role in ('kpi','media'),mark_contrast_checks=mark_checks,
            paragraph_gap=row.get('paragraph_gap',policy['paragraph_gap']),paragraph_spacing_variant=row.get('paragraph_spacing_variant','original')))
        native_hashes.append(e.sha(e.raw(group)))
    collisions=[]
    for i,one in enumerate(plan):
        for j,two in enumerate(plan[i+1:],i+1):
            if not e.valid_pair(source.components[i],one['box'],source.components[j],two['box'],policy['component_gap']-.1):
                collisions.append([one['component_id'],two['component_id']])
    if collisions:issues.append('Components collide or violate source reading relationships.')
    if e.sha(source.path.read_bytes())!=source.digest:issues.append('Locked source changed.')
    return dict(schema='riskscribe.surface_reflow_validation.v1',status='passed' if not issues else 'failed',
        passed=not issues,issues=issues,components=components,chart_checks=chart_checks,
        canonical_wording_and_reading_order_preserved=all_expected==all_text,
        canonical_record_count=sum(len(c.chart['records']) for c in source.components if c.chart),
        native_component_count=len(plan),boundary_overflow_count=sum('overflows' in s or 'leaves' in s for s in issues),
        collision_count=len(collisions),collisions=collisions,source_sha256=source.digest,
        source_unchanged=e.sha(source.path.read_bytes())==source.digest,
        native_component_sha256=native_hashes,artwork_modified=False,cover_up_boxes_added=False,
        contrast_threshold=policy['contrast_ratio'],contrast_required_fraction=policy['contrast_fraction'],
        minimum_font_relaxation=policy.get('minimum_font_relaxation',0.),aesthetic_approval=False)
