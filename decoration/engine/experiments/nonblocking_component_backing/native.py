"""CPU native placement, measured readability and unconditional composition.

The frozen fitters and validators are read-only dependencies. Their diagnostics
never authorize or veto this experiment's exports. Complete original geometry
is the deterministic fallback when bounded geometry optimization is infeasible.
"""
from __future__ import annotations

import base64
from copy import deepcopy
import hashlib
import inspect
import json
from pathlib import Path
import re
import shutil
import sys
import threading

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter

HERE=Path(__file__).resolve().parent
ADAPTIVE=HERE.parent/'adaptive_decoration_v2'
AUTOMATIC=HERE.parent/'automatic_decoration'
GENERAL=HERE.parent/'generalized_template_fit'
_import_search_path=list(sys.path)
try:
    for directory in (GENERAL,AUTOMATIC,ADAPTIVE):
        if str(directory) not in sys.path:sys.path.insert(0,str(directory))
    import adaptive_native as frozen
    import adaptive_surface_detection as surfaces
    import adaptive_surface_pockets  # Load the frozen fitter's delayed import.
    import outline_wordwrap          # Load its data-independent wrapping helper.
    import native_layout             # Independent frame certification's helper.
    import validation as independent
    from native_browser import render_and_validate
    from raster_cache import exact_raster_cache
finally:
    # Frozen dependencies historically prepend their own module directories.
    # Do not let those paths shadow this experiment's reporting/tests/imports.
    sys.path[:]=_import_search_path

e=frozen.e
_FIT_LOCK=threading.RLock()


def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')


def _safe_ink_nonblocking(background,alpha,seed,minimum,threshold=245,normal=False,light_text=False):
    """Return an ink even when its observed contrast fails; retain the failure."""
    if not np.any(alpha>=threshold):
        return seed,dict(passed=True,applicable=False,fraction=1.,sampled_pixels=0,
                         required_ratio=minimum,reason='No opaque samples, including zero-valued marks.')
    # The exported-pixel threshold stays 4.5/3.0. Modest pigment headroom keeps
    # rounding differences between fitting and Chromium from adding a plate to
    # otherwise clean paper solely for a marginal color choice.
    design=max(minimum,6. if threshold>=245 else 4.5)
    ink,check=frozen._safe_ink(background,alpha,seed,design,threshold,normal,light_text)
    if ink is None:
        ink,check=frozen._safe_ink(background,alpha,seed,minimum,threshold,normal,light_text)
    if ink is None:
        ink='#FFFFFF' if light_text else '#101010'
        check=dict(check or {},passed=False,nonblocking=True,ink_endpoint_used=True)
    return ink,check


def _detection_nonblocking(source,art,plan,policy):
    """Observed surfaces are options; measured blueprint surfaces are fallbacks."""
    detected=surfaces.detect_surfaces(source,art,plan,policy)
    source_obj,_,_,audit=frozen._source(source.path)
    ink={row['component_id']:row['actual_ink_bbox'] for row in audit}
    for component,row in zip(source_obj.components,plan):
        record=detected['components'][component.id]
        candidates=record['candidates']
        boxes=[component.box,row.get('allowed_envelope',component.box)]
        x,y,w,h=ink[component.id]
        boxes.append([max(0,x-2),max(0,y-2),min(source.width,max(0,x-2)+w+4)-max(0,x-2),
                      min(source.height,max(0,y-2)+h+4)-max(0,y-2)])
        for box in boxes:
            a,b,c,d=map(int,np.rint(box))
            if min(c,d)<=4:continue
            sample=np.asarray(art)[b:b+d,a:a+c]
            hero_dark=component.role=='kpi' and sample.size and float(np.median(e.light(sample)))<.30
            polarity='dark' if hero_dark else 'light'
            candidates.append(dict(box=[a,b,c,d],polarity=polarity,score=10.,
                ink_hex='#FAF6EE' if hero_dark else detected['palette']['ink_hex'],
                inscribed_in_usable_mask=False,nonblocking_blueprint_fallback=True,
                native_glyph_fit_verified=False))
        detected['audit']['components'][component.id]=deepcopy(record)
    return detected


def _isolated_fit(artwork,prepared,fit):
    source=inspect.getsource(frozen.fit_artwork)
    old='    from adaptive_surface_detection import detect_surfaces,serializable_detection'
    if source.count(old)!=1:raise ValueError('Frozen fitter import hook differs.')
    source=source.replace(old,'    detect_surfaces,serializable_detection = cpu_detect, cpu_serializable')
    cost="score=font_cost+displacement+.2*(1-reflow_audit.get('plot_width_factor',1.)),"
    if source.count(cost)!=1:raise ValueError('Frozen fitter candidate score hook differs.')
    source=source.replace(cost,"score=font_cost+displacement+.2*(1-reflow_audit.get('plot_width_factor',1.))+1000.*(not check.get('passed',False) or any(not m['contrast'].get('passed',False) for m in marks)),")
    namespace=dict(frozen.fit_artwork.__globals__,cpu_detect=_detection_nonblocking,
                   cpu_serializable=surfaces.serializable_detection,_safe_ink=_safe_ink_nonblocking)
    exec(compile(source,str(HERE/'native.py')+':isolated_nonblocking_fit','exec'),namespace)
    with _FIT_LOCK:
        with exact_raster_cache(e) as cache:
            result=namespace['fit_artwork'](artwork,prepared,fit,.15,allow_relaxation=True)
    save(Path(fit)/'exact_raster_cache.json',cache.stats())
    return result


def _original_page(cache,artwork):
    source,_,packet,audit=frozen._source(cache['source_svg'])
    original=e.SafeET.fromstring(Path(cache['source_svg']).read_bytes())
    page=e.canvas(source.width,source.height)
    page.append(e.el('title',text=packet['manifest']['title']))
    page.append(e.el('metadata',{'id':'riskscribe-manifest'},json.dumps(packet,ensure_ascii=False,sort_keys=True)))
    for node in original:
        if e.tag(node)=='defs':page.append(deepcopy(node))
    page.append(e.el('image',dict(x=0,y=0,width=source.width,height=source.height,
        href='data:image/png;base64,'+base64.b64encode(Path(artwork).read_bytes()).decode())))
    owner=e.el('g',{'id':'native-verified-content'});page.append(owner)
    back=np.asarray(Image.open(artwork).convert('RGB'));plans=[]
    for component,a in zip(source.components,audit):
        group=deepcopy(frozen._original_group(component))
        x,y,w,h=a['actual_ink_bbox'];bx,by,bw,bh=component.box
        crop=back[int(by):int(by+bh),int(bx):int(bx+bw)]
        hero=component.role=='kpi' and float(np.median(e.light(crop)))<.30
        ink='#FAF6EE' if hero else '#23201D'
        for node in group.iter():
            if node.get('data-text') is not None:node.set('fill',ink)
        wrapper=e.el('g',{'data-component':component.id,'data-binding-id':component.id,
            'style':'mix-blend-mode:'+('normal' if hero or component.role=='media' else 'multiply'),
            'transform':'translate(0 0) scale(1)'})
        wrapper.append(group);owner.append(wrapper)
        plans.append(dict(component_id=component.id,box=[x,y,w,h],surface_box=list(component.box),
            ink_box=[x,y,w,h],scale=1.,ink=ink,
            ink_blend_mode='normal' if hero or component.role=='media' else 'multiply',
            native_reflow=dict(chart_plot_compacted=False,outlined_wordwrap_applied=False,
                               plot_width_factor=1.,frozen_native_chart=True),
            original_display_strings=frozen.visible_lines(frozen._original_group(component))))
    frozen._expand_glyph_uses(page)
    return source,page,plans


def _palette_ready(page,plans,cache):
    """Hue-preserving quantitative pigment darkening, independently replayable."""
    original=e.SafeET.fromstring(Path(cache['source_svg']).read_bytes())
    packet=independent._packet(original)
    source_groups=independent._groups(original,source=True);groups=independent._groups(page)
    by_id={row['component_id']:row for row in plans};traces=[]
    for chart in packet['manifest']['content']:
        if chart['kind']!='chart':continue
        identity=chart['id'];before=independent._native_group(source_groups[identity],identity)
        after=independent._native_group(groups[identity],identity)
        first=independent.bind_quantitative(before,chart);second=independent.bind_quantitative(after,chart)
        if not first['passed'] or not second['passed'] or len(first['nodes'])!=len(second['nodes']):continue
        mapping={};used=set()
        for pigment in sorted(independent._paint_colors(first['nodes'])):
            seed=frozen._rgb(pigment)
            chosen=pigment
            for factor in np.linspace(1.,0.,1001):
                rgb=np.rint(seed*factor).astype(int);candidate=frozen._hex(rgb).lower()
                # Include the weakest quantitative alpha accepted by the validator.
                printed=255.*(1-230/255)+rgb*(230/255)
                ratio=1.05/(float(e.light(printed))+.05)
                if ratio>=3.8 and candidate not in used:chosen=candidate;break
            mapping[pigment]=chosen;used.add(chosen)
        for a,b in zip(first['nodes'],second['nodes']):
            for key in ('fill','stroke'):
                pigment=a.get(key,'').lower()
                if pigment in mapping:b.set(key,mapping[pigment])
        receipt=dict(color_map=mapping,canonical_binding_method=first['method'],
            method='Complete injective hue-preserving RGB darkening for native quantitative ink',
            geometry_changed=False,reference_grid_and_frame_paint_changed=False,
            required_exported_ratio=3.,design_paper_ratio=3.8)
        by_id[identity]['quantitative_palette_sync']=receipt
        traces.append(dict(component_id=identity,**receipt))
    return traces


def _write_page(page,plans,source,folder,artwork,*,diagnose=False,cache=None):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    svg=folder/'final_infographic.svg';png=folder/'final_infographic.png'
    svg.write_bytes(e.raw(page));save(folder/'fit_plan.json',plans)
    try:
        browser=render_and_validate(svg,png,source,plans)
    except Exception as error:
        browser=dict(passed=False,status='diagnostic_error',error_class=type(error).__name__,
            error=independent.safe_message(error),remote_calls=0,
            png_renderer_fallback='CairoSVG; Chromium was attempted and its failure is passive')
        e.raster(page,source.width,source.height).convert('RGB').save(png)
    save(folder/'browser_validation.json',browser)
    diagnostics=dict(chromium=browser)
    if diagnose and cache:
        try:proof=independent.validate_fit(folder,cache['source_svg'],artwork)
        except Exception as error:proof=dict(passed=False,error_class=type(error).__name__,error=independent.safe_message(error))
        diagnostics.update(_diagnostic_summary(proof,browser))
        diagnostics['canonical']=canonical_preservation(cache['source_svg'],svg,plans)
        save(folder/'canonical_preservation.json',diagnostics['canonical'])
    return dict(final_png_path=str(png.resolve()),final_svg_path=str(svg.resolve()),
                fit_dir=str(folder.resolve()),diagnostics=diagnostics)


def canonical_preservation(source_svg,final_svg,plans):
    """Check content independently even when browser diagnostics cannot finish."""
    try:
        original=e.SafeET.fromstring(Path(source_svg).read_bytes())
        final=e.SafeET.fromstring(Path(final_svg).read_bytes())
        source_groups=independent._groups(original,source=True);groups=independent._groups(final)
        packet=independent._packet(original);complete=packet==independent._packet(final)
        definitions={node.get('id'):node for node in original.iter() if e.tag(node)=='path' and node.get('id')}
        components=[]
        for identity,source_group in source_groups.items():
            target=groups.get(identity)
            if target is None:
                components.append(dict(component_id=identity,wording_exact=False,glyphs_exact=False,images_exact=False));continue
            before=independent._native_group(source_group,identity);after=independent._native_group(target,identity)
            components.append(dict(component_id=identity,
                wording_exact=independent._words(source_group)==independent._words(target),
                glyphs_exact=independent._glyph_identity(source_group,target,definitions),
                images_exact=[n for n in independent._shape_inventory(before) if n['tag']=='image']==
                             [n for n in independent._shape_inventory(after) if n['tag']=='image']))
        charts=independent._chart_checks(packet,source_groups,groups,{r['component_id']:r for r in plans},original)
        once=set(source_groups)==set(groups)
        passed=complete and once and all(all(row[key] for key in ('wording_exact','glyphs_exact','images_exact')) for row in components) and all(row['passed'] for row in charts)
        return dict(passed=bool(passed),status='passed' if passed else 'failed',measured=True,
            complete_source_metadata_unchanged=complete,all_components_present_once=once,
            canonical_records=sum(len(row.get('table',{}).get('rows',[])) for row in packet['manifest']['content'] if row['kind']=='chart'),
            components=components,quantitative_geometry=charts,source_svg_sha256=sha(source_svg),final_svg_sha256=sha(final_svg),
            method='Direct immutable metadata, native wording/glyph/image and canonical chart binding; independent of browser availability',passive=True)
    except Exception as error:
        return dict(passed=None,status='unmeasured',measured=False,error_class=type(error).__name__,
                    error=independent.safe_message(error),passive=True)


def _diagnostic_summary(proof,browser):
    components=proof.get('components',[])
    text=[row['text_contrast'] for row in components if row.get('text_contrast',{}).get('pixels',0)>0]
    marks=[mark['contrast'] for row in components for mark in row.get('quantitative_contrast',[])]
    canonical=dict(passed=bool(proof.get('complete_source_metadata_unchanged') and proof.get('all_components_present_once') and
        all(row.get('wording_display_strings_exact') and row.get('glyph_reference_sequence_and_path_shapes_exact') and row.get('informative_images_preserved') for row in components)
        and all(row.get('passed') for row in proof.get('quantitative_geometry',[]))),
        canonical_records=proof.get('canonical_records'),complete_source_metadata_unchanged=proof.get('complete_source_metadata_unchanged'),
        all_components_present_once=proof.get('all_components_present_once'),source_svg_sha256=proof.get('source_svg_sha256'))
    def weighted(samples,empty):
        count=sum(row.get('pixels',0) for row in samples)
        return float(sum(row.get('pixels',0)*row.get('passing_fraction',float(row.get('passed',False))) for row in samples)/count) if count else empty
    wcag=dict(passed=bool(text and all(row.get('passed') for row in text) and all(row.get('passed') for row in marks)) if components else None,
        measured=bool(components),status=('passed' if proof.get('passed') else 'failed') if components else 'unmeasured',
        text_pass_fraction=weighted(text,0.),quantitative_pass_fraction=weighted(marks,1.),
        text_component_pass_fraction=float(np.mean([row.get('passed',False) for row in text])) if text else 0.,
        quantitative_component_pass_fraction=float(np.mean([row.get('passed',False) for row in marks])) if marks else 1.,
        text_components=len(text),quantitative_components=len(marks),components=components,
        measurement=proof.get('measurement'),independent_proof=proof,passive=True)
    if not components:
        for key in ('text_pass_fraction','quantitative_pass_fraction','text_component_pass_fraction','quantitative_component_pass_fraction'):
            wcag[key]=None
    return dict(canonical=canonical,chromium=browser,wcag=wcag)


def prepare_geometry(cache,workdir,artwork=None):
    """Measure all native components; use reflow candidates without any veto."""
    folder=Path(workdir).resolve();folder.mkdir(parents=True,exist_ok=True)
    artwork=Path(artwork or cache['artworks'][0]['path']).resolve()
    fit=folder/'geometry_fit';fallback_reason=None
    try:
        _isolated_fit(artwork,cache['prepared_dir'],fit)
        if not (fit/'final_infographic.svg').exists():raise ValueError('Bounded native optimizer had no complete geometric solution.')
        page=e.SafeET.fromstring((fit/'final_infographic.svg').read_bytes());plans=read(fit/'fit_plan.json')
        source,_,_,_=frozen._source(cache['source_svg'])
    except Exception as error:
        fallback_reason=independent.safe_message(error)
        source,page,plans=_original_page(cache,artwork)
        fit=folder/'complete_original_geometry'
        _write_page(page,plans,source,fit,artwork)
    # Native colors are data-independent editorial styling. Shape, glyph and
    # record identity are still checked by the untouched independent validator.
    palette=_palette_ready(page,plans,cache)
    styled=folder/'geometry';result=_write_page(page,plans,source,styled,artwork)
    roles={component.id:component.role for component in source.components}
    geometry=dict(schema='riskscribe.nonblocking_native_geometry.v1',fit_dir=str(styled),
        source_svg=cache['source_svg'],prepared_dir=cache['prepared_dir'],cache=cache,
        width=source.width,height=source.height,plan=plans,roles=roles,
        maximum_font_floor_relaxation=.15,original_geometry_fallback=fallback_reason is not None,
        fallback_reason=fallback_reason,palette_sync=palette,api_calls=0,
        final_svg_path=result['final_svg_path'],final_png_path=result['final_png_path'])
    save(folder/'geometry.json',geometry)
    return geometry


def reuse_geometry(cache,workdir,artwork=None,*,path_remap=None):
    """Verify and reuse an existing complete geometry without rerunning its fit.

    Archived files are read only. Path relocation changes this runtime object,
    never historical SVG/PNG/browser evidence or its JSON bytes.
    """
    folder=Path(workdir).resolve();record_path=folder/'geometry.json'
    geometry=read(record_path);original_record_sha=sha(record_path)
    def remap(value):
        if isinstance(value,dict):return {key:remap(item) for key,item in value.items()}
        if isinstance(value,list):return [remap(item) for item in value]
        if isinstance(value,str) and path_remap:
            old,new=map(lambda p:str(Path(p).resolve()),path_remap)
            if value==old or value.startswith(old+'\\') or value.startswith(old+'/'):
                return new+value[len(old):]
        return value
    geometry=remap(geometry)
    artwork=Path(artwork or cache['artworks'][0]['path']).resolve()
    allowed={row['sha256'] for row in cache['artworks']}
    if sha(artwork) not in allowed:raise ValueError('Reused geometry background is not an exact cached painting.')
    previous=geometry.get('cache',{})
    if previous.get('source_svg_sha256')!=cache['source_svg_sha256'] or previous.get('input_sha256')!=cache['input_sha256']:
        raise ValueError('Reused native geometry belongs to different canonical content.')
    svg=Path(geometry['final_svg_path']);png=Path(geometry['final_png_path']);fit=Path(geometry['fit_dir'])
    plan_path=fit/'fit_plan.json';plans=read(plan_path)
    if plans!=geometry['plan']:raise ValueError('Reused fit plan differs from its saved geometry.')
    page=e.SafeET.fromstring(svg.read_bytes());images=[node for node in page if e.tag(node)=='image']
    if len(images)!=1:raise ValueError('Reused geometry does not contain exactly one background image.')
    value=images[0].get('href','')
    if not value.startswith('data:image/png;base64,') or hashlib.sha256(base64.b64decode(value.split(',',1)[1],validate=True)).hexdigest()!=sha(artwork):
        raise ValueError('Reused geometry embeds a different raw painting.')
    source,_,packet,_=frozen._source(cache['source_svg'])
    if geometry['width']!=source.width or geometry['height']!=source.height:
        raise ValueError('Reused geometry changed the canonical canvas.')
    identities={component.id for component in source.components}
    if {row['component_id'] for row in plans}!=identities or len(plans)!=len(identities):
        raise ValueError('Reused geometry omits or repeats a native component.')
    font_sizes=frozen._source_font_sizes(source,packet['layout']);by_id={c.id:c for c in source.components}
    for row in plans:
        x,y,w,h=row['box']
        if min(w,h)<=0 or x<0 or y<0 or x+w>source.width+.5 or y+h>source.height+.5:
            raise ValueError('Reused native component leaves the canvas.')
        minimum=frozen._font_floor(by_id[row['component_id']],packet['manifest'],packet['layout'],.15,font_sizes,frozen._policy())
        if row.get('scale',1.)+1e-8<minimum:raise ValueError('Reused font scale violates its bounded floor.')
    if any(frozen._collide(a['box'],b['box']) for i,a in enumerate(plans) for b in plans[i+1:]):
        raise ValueError('Reused native component boxes collide.')
    browser_geometry=fit/'browser/geometry.json';rendered=fit/'browser/rendered.png';browser_report=fit/'browser_validation.json'
    measured=read(browser_geometry);browser=read(browser_report)
    if measured.get('source_svg_sha256')!=sha(svg) or browser.get('published_png_from_exact_exported_svg') is not True:
        raise ValueError('Reused Chromium evidence is not bound to this SVG.')
    with Image.open(rendered) as first,Image.open(png) as second:
        if first.size!=(source.width,source.height) or second.size!=first.size or not np.array_equal(np.asarray(first.convert('RGB')),np.asarray(second.convert('RGB'))):
            raise ValueError('Reused raw PNG differs from the exact Chromium render.')
    canonical=canonical_preservation(cache['source_svg'],svg,plans)
    if canonical.get('passed') is not True:raise ValueError('Reused native glyph/word/chart identity is not verified.')
    evidence=[record_path,svg,png,plan_path,browser_geometry,rendered,browser_report]
    request_path=folder.parent.parent/'request.json'
    origin_request=read(request_path) if request_path.is_file() else {}
    if origin_request:
        if origin_request.get('source_svg_sha256')!=cache['source_svg_sha256'] or origin_request.get('source_input_sha256')!=cache['input_sha256']:
            raise ValueError('Archived geometry request belongs to different canonical content.')
        if origin_request.get('artwork_sha256')!=[row['sha256'] for row in cache['artworks']]:
            raise ValueError('Archived geometry request used different paintings.')
        evidence.append(request_path)
    # A valid existing alpha receipt makes the reuse path entirely read-only.
    mask_dir=folder.parent/'readability';mask_receipt=mask_dir/'mask_receipt.json'
    if mask_receipt.is_file():
        receipt=read(mask_receipt)
        for name,expected in receipt.get('files',{}).items():
            path=(mask_dir/name).resolve()
            if not path.is_relative_to(mask_dir.resolve()) or not path.is_file() or sha(path)!=expected:
                raise ValueError('Reused Chromium alpha evidence changed.')
            evidence.append(path)
        evidence.append(mask_receipt)
        geometry['_reused_mask_dir']=str(mask_dir)
    geometry['cache']=cache
    geometry['geometry_reuse']=dict(schema='riskscribe.nonblocking_geometry_reuse.v1',
        verified=True,read_only=True,native_fitter_reran=False,api_calls=0,
        geometry_json_path=str(record_path),geometry_json_sha256=original_record_sha,
        source_svg_sha256=cache['source_svg_sha256'],raw_artwork_sha256=sha(artwork),
        canonical_preservation=canonical,component_bounds_and_font_floor_verified=True,
        raw_png_matches_exact_chromium_export=True,
        origin_native_source_sha256=origin_request.get('code_sha256',{}).get('native.py'),
        path_remap=[str(Path(v).resolve()) for v in path_remap] if path_remap else None,
        files={str(path.resolve()):sha(path) for path in sorted(set(evidence))})
    return geometry


def _ensure_masks(geometry,workdir=None):
    if '_masks' in geometry:return geometry['_masks']
    folder=Path(geometry.get('_reused_mask_dir') or workdir or Path(geometry['fit_dir'])/'readability_masks')
    try:
        independent.render_outline_masks(geometry['final_svg_path'],folder)
        text=np.asarray(Image.open(folder/'text_alpha.png').convert('RGBA'))
        marks=np.asarray(Image.open(folder/'bar_alpha.png').convert('RGBA'))
        method='Actual Chromium native text/quantitative RGBA masks, paint/blend retained'
    except Exception as error:
        page=e.SafeET.fromstring(Path(geometry['final_svg_path']).read_bytes())
        from chrome_masks import mask_svg
        text=np.asarray(e.raster(e.SafeET.fromstring(mask_svg(page,'text')[0]),geometry['width'],geometry['height']).convert('RGBA'))
        marks=np.asarray(e.raster(e.SafeET.fromstring(mask_svg(page,'bar')[0]),geometry['width'],geometry['height']).convert('RGBA'))
        method='CairoSVG passive diagnostic fallback after Chromium masks error: '+independent.safe_message(error)
    masks={}
    for row in geometry['plan']:
        identity=row['component_id'];x,y,w,h=row['box']
        left,top=max(0,int(np.floor(x))),max(0,int(np.floor(y)))
        right,bottom=min(geometry['width'],int(np.ceil(x+w))),min(geometry['height'],int(np.ceil(y+h)))
        record=dict(box=[left,top,right-left,bottom-top],blend=row.get('ink_blend_mode','multiply'),method=method)
        for name,data,threshold in (('text',text,245),('quantitative',marks,230)):
            crop=data[top:bottom,left:right];yy,xx=np.where(crop[...,3]>=threshold)
            record[name]=dict(y=yy+top,x=xx+left,rgba=crop[yy,xx],threshold=threshold)
        masks[identity]=record
    geometry['_masks']=masks
    return masks


def _measure_samples(rgb,samples,blend,required):
    if len(samples['x'])==0:return dict(passed=True,applicable=False,pixels=0,fraction=1.,minimum_ratio=None,required_ratio=required)
    colors=np.asarray(rgb)[samples['y'],samples['x']].astype(float)
    ink=samples['rgba'][:,:3].astype(float);alpha=samples['rgba'][:,3,None].astype(float)/255.
    pigment=ink if blend=='normal' else colors*ink/255.
    printed=np.rint(colors*(1-alpha)+pigment*alpha)
    before=e.light(colors);after=e.light(printed)
    ratio=(np.maximum(before,after)+.05)/(np.minimum(before,after)+.05)
    fraction=float(np.mean(ratio>=required))
    return dict(passed=fraction>=.99,applicable=True,pixels=len(ratio),fraction=fraction,
        minimum_ratio=float(np.min(ratio)),required_ratio=required,required_fraction=.99)


def component_contrast(rgb,geometry,component_id):
    record=_ensure_masks(geometry)[component_id]
    def project(samples,required):
        if record['blend']=='multiply' and 'raw_multiply_factor' in samples and len(samples['x']):
            colors=np.asarray(rgb)[samples['y'],samples['x']].astype(float)
            printed=np.clip(np.rint(colors*samples['raw_multiply_factor']),0,255)
            before=e.light(colors);after=e.light(printed)
            ratios=(np.maximum(before,after)+.05)/(np.minimum(before,after)+.05)
            fraction=float(np.mean(ratios>=required))
            return dict(passed=fraction>=.99,applicable=True,pixels=len(ratios),fraction=fraction,
                minimum_ratio=float(ratios.min()),required_ratio=required,required_fraction=.99,
                estimated=True,guaranteed=False,
                prediction='RGB multiply response calibrated to the actual raw Chromium composite; 8-bit projection remains approximate')
        return dict(_measure_samples(rgb,samples,record['blend'],required),estimated=True,guaranteed=False)
    text=project(record['text'],4.5)
    marks=project(record['quantitative'],3.)
    return dict(passed=bool(text['passed'] and marks['passed']),text=text,quantitative=marks,
                measurement='Estimated candidate contrast; actual raw classification and final independent pixel diagnostics are authoritative',
                alpha_measurement=record['method'],estimated=True,guaranteed=False)


def _actual_samples(background,printed,samples,required):
    if len(samples['x'])==0:return dict(passed=True,applicable=False,pixels=0,fraction=1.,minimum_ratio=None,required_ratio=required,measured=True)
    first=e.light(background[samples['y'],samples['x']]);second=e.light(printed[samples['y'],samples['x']])
    ratios=(np.maximum(first,second)+.05)/(np.minimum(first,second)+.05)
    fraction=float(np.mean(ratios>=required))
    return dict(passed=fraction>=.99,applicable=True,pixels=len(ratios),fraction=fraction,
        minimum_ratio=float(ratios.min()),first_percentile_ratio=float(np.quantile(ratios,.01)),
        required_ratio=required,required_fraction=.99,measured=True,
        measurement='Actual raw geometry PNG versus untouched painting at the native Chromium alpha samples')


def evaluate_raw(artwork,geometry,workdir=None):
    rgb=np.asarray(Image.open(artwork).convert('RGB')) if isinstance(artwork,(str,Path)) else np.asarray(artwork)
    _ensure_masks(geometry,workdir)
    printed=np.asarray(Image.open(geometry['final_png_path']).convert('RGB'))
    if printed.shape!=rgb.shape:raise ValueError('Raw printed geometry and original painting dimensions differ.')
    for record in geometry['_masks'].values():
        for name in ('text','quantitative'):
            samples=record[name]
            if not len(samples['x']):continue
            background=rgb[samples['y'],samples['x']].astype(float)
            actual=printed[samples['y'],samples['x']].astype(float)
            alpha=samples['rgba'][:,3,None].astype(float)/255.
            fallback=(1-alpha)+samples['rgba'][:,:3].astype(float)/255.*alpha
            samples['raw_multiply_factor']=np.divide(actual,background,out=fallback.copy(),where=background>0)
            samples['zero_raw_background_channels']=int(np.count_nonzero(background==0))
    smooth=gaussian_filter(e.light(rgb),1.15);rows=[]
    clutter_union=np.zeros(rgb.shape[:2],dtype=bool)
    for plan in geometry['plan']:
        identity=plan['component_id'];samples=geometry['_masks'][identity]
        contrast=dict(text=_actual_samples(rgb,printed,samples['text'],4.5),
                      quantitative=_actual_samples(rgb,printed,samples['quantitative'],3.))
        contrast['passed']=bool(contrast['text']['passed'] and contrast['quantitative']['passed'])
        x,y,w,h=_ensure_masks(geometry)[identity]['box'];crop=smooth[y:y+h,x:x+w]
        gy,gx=np.gradient(crop) if min(crop.shape)>1 else (np.zeros_like(crop),np.zeros_like(crop))
        clutter_mask=np.hypot(gx,gy)>.055
        clutter_pixels=int(np.count_nonzero(clutter_mask))
        clutter_union[y:y+h,x:x+w]|=clutter_mask
        hero=geometry['roles'][identity]=='kpi' and plan.get('ink_blend_mode')=='normal' and float(np.median(crop))<.35
        rows.append(dict(component_id=identity,box=[x,y,w,h],role=geometry['roles'][identity],
            hero_dark=hero,raw_readable=contrast['passed'],needs_backing=not contrast['passed'] and not hero,
            text_contrast=contrast['text'],quantitative_contrast=contrast['quantitative'],
            luminance_variance=float(np.var(crop)),clutter_pixels=clutter_pixels,
            clutter_fraction=clutter_pixels/max(1,w*h),median_luminance=float(np.median(crop)),
            raw_contrast_passed=contrast['passed'],
            raw_measurement='Actual exported raw geometry PNG versus the cached painting; not a color/alpha estimate'))
    applicable=[r['text_contrast'] for r in rows if r['text_contrast']['applicable']]
    quantitative=[r['quantitative_contrast'] for r in rows if r['quantitative_contrast']['applicable']]
    failures=sum(not r['raw_readable'] for r in rows);clutter=int(np.count_nonzero(clutter_union))
    diagnostics=dict(failing_components=failures,
        total_clutter_area=clutter,text_pass_fraction=float(np.mean([r['passed'] for r in applicable])) if applicable else 1.,
        quantitative_pass_fraction=float(np.mean([r['passed'] for r in quantitative])) if quantitative else 1.,
        passed=all(r['raw_readable'] for r in rows),passive=True,api_calls=0,
        raw_measurement='Actual native geometry PNG at same-renderer Chromium alpha samples',
        opacity_projection_is_estimated=True,raw_geometry_png_sha256=sha(geometry['final_png_path']))
    result=dict(components=rows,diagnostics=diagnostics,failing_component_count=failures,
                clutter_area_pixels=clutter)
    if workdir:save(Path(workdir)/'raw_readability.json',result)
    return result


def protected_mask(geometry,components=None):
    mask=np.zeros((geometry['height'],geometry['width']),dtype=bool)
    eligible={r['component_id'] for r in components or [] if r.get('raw_readable') or r.get('hero_dark')}
    for identity,row in _ensure_masks(geometry).items():
        if identity not in eligible:continue
        for name in ('text','quantitative'):mask[row[name]['y'],row[name]['x']]=True
    return mask


def render_final(artwork,geometry,outdir):
    """Always write both exports first, then run unchanged passive diagnostics."""
    outdir=Path(outdir).resolve();outdir.mkdir(parents=True,exist_ok=True)
    if isinstance(artwork,np.ndarray):
        artwork_path=outdir/'adapted_artwork.png';Image.fromarray(artwork.astype(np.uint8)).save(artwork_path)
    else:artwork_path=Path(artwork).resolve()
    page=e.SafeET.fromstring(Path(geometry['final_svg_path']).read_bytes())
    images=[n for n in page if e.tag(n)=='image']
    images[0].set('href','data:image/png;base64,'+base64.b64encode(artwork_path.read_bytes()).decode())
    source,_,_,_=frozen._source(geometry['source_svg'])
    result=_write_page(page,geometry['plan'],source,outdir,artwork_path,diagnose=True,cache=geometry['cache'])
    result['artwork_path']=str(artwork_path);result['nonblocking_export']=True
    return result


def fallback_original(cache,artwork,outdir):
    source,page,plans=_original_page(cache,artwork)
    palette=_palette_ready(page,plans,cache)
    result=_write_page(page,plans,source,outdir,artwork,diagnose=True,cache=cache)
    result.update(original_geometry_fallback=True,nonblocking_export=True,palette_sync=palette)
    return result


def render_original(cache,outpath):
    """Render the untouched source SVG as the gallery's original layout."""
    source,_,_,_=frozen._source(cache['source_svg']);path=Path(outpath);path.parent.mkdir(parents=True,exist_ok=True)
    e.raster(e.SafeET.fromstring(Path(cache['source_svg']).read_bytes()),source.width,source.height).convert('RGB').save(path)
    return str(path.resolve())
