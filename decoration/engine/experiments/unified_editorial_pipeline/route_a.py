"""Bounded Route-A CPU fitting and optional one-edit surgical integration.

There is no model client, image backend, visual-review controller or retry loop
here. A caller supplies a single masked-edit callback and a nonblocking native
compositor. Three or more repairs escalate before any image dispatch; a failed
single edit falls back to local CPU composition without a new model call.
"""
from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE=Path(__file__).resolve().parent
FROZEN=HERE.parent/'adaptive_decoration_v2'
FLOOR=.15
_MODULES=None


def _read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def _sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def _save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')


def _load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);sys.modules[name]=module;spec.loader.exec_module(module)
    return module


def _frozen_modules():
    global _MODULES
    if _MODULES is None:
        search=list(sys.path)
        try:
            base=_load('_unified_route_a_cpu_base',HERE.parent/'nonblocking_component_backing/native.py')
            planner=_load('_unified_route_a_target_planner',FROZEN/'target_planner.py')
            enrichment=_load('_unified_route_a_enrichment',FROZEN/'stage2_native.py')
            seam=_load('_unified_route_a_seam',FROZEN/'seam_rescue.py')
            ink=_load('_unified_route_a_native_ink',FROZEN/'native_ink.py')
            _MODULES=dict(base=base,native=base.frozen,independent=base.independent,
                planner=planner,enrichment=enrichment,seam=seam,ink=ink)
        finally:sys.path[:]=search
    return _MODULES


def _stage_hashes():
    return {name:_sha(FROZEN/name) for name in ('adaptive_native.py','adaptive_surface_detection.py','adaptive_surface_pockets.py')}


def _manifest_bound(path,root):
    """Bind a cached diagnostic to its nearest encompassing audited manifest."""
    path,root=Path(path).resolve(),Path(root).resolve()
    for parent in path.parents:
        if not parent.is_relative_to(root):break
        manifest=parent/'manifest.json'
        if manifest.is_file():
            expected=_read(manifest).get('files',{}).get(path.relative_to(parent).as_posix())
            if isinstance(expected,dict):expected=expected.get('sha256')
            if expected==_sha(path):return dict(path=str(manifest),sha256=_sha(manifest))
    return None


def _calibration_bound(summary,root):
    """Validate the calibrator's renderer/policy fingerprint before adoption."""
    root=Path(root);stamp_path=root/'CALIBRATION_INPUTS.json'
    if not stamp_path.is_file():return None
    stamp=_read(stamp_path)
    if stamp.get('api_calls')!=0:return None
    paths=stamp.get('actual_stage1_module_files',[])
    if len(paths)!=3:return None
    previous={Path(p).name:stamp.get('files',{}).get(str(Path(p))) for p in paths}
    if previous!=_stage_hashes():return None
    if any(not Path(p).is_file() or _sha(p)!=previous[Path(p).name] for p in paths):return None
    modules=_frozen_modules();policy=modules['native']._policy()
    digest=hashlib.sha256(json.dumps(policy,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    if stamp.get('policy_canonical_sha256')!=digest:return None
    return dict(path=str(stamp_path.resolve()),sha256=_sha(stamp_path),summary_sha256=_sha(summary))


def _request_bound(stage1,root):
    request=stage1.parent/'run_request.json'
    if not request.is_file() or not _manifest_bound(request,root):return None
    recorded={Path(p).name:v for p,v in _read(request).get('stage1_code',{}).items()}
    return dict(path=str(request),sha256=_sha(request)) if recorded==_stage_hashes() else None


def _verified_rows(cache,root):
    root=Path(root)
    if not root.is_dir():return []
    case=cache['case_id'];candidates=[]
    case_dir=root/'cases'/case
    if case_dir.is_dir():
        for path in case_dir.rglob('stage1.json'):
            manifest=_manifest_bound(path,root);request=_request_bound(path,root)
            if manifest and request:candidates.append((path,dict(manifest=manifest,request=request)))
    summary=root/case/'SUMMARY.json'
    if summary.is_file():
        stamp=_calibration_bound(summary,root)
        if stamp:candidates.append((summary,dict(calibration=stamp)))
    result=[]
    for path,binding in candidates:
        for row in _read(path).get('attempts',[]):
            if abs(float(row.get('relaxation',-1))-FLOOR)>1e-9:continue
            artwork=next((a for a in cache['artworks'] if a['attempt']==row.get('attempt')),None)
            if not artwork or row.get('source_svg_sha256')!=cache['source_svg_sha256']:continue
            if row.get('artwork_sha256')!=artwork['sha256'] or _sha(artwork['path'])!=artwork['sha256']:continue
            fit=Path(row['fit_dir']);geometry=fit/'candidate_geometry.json';validation=fit/'validation_report.json'
            if not geometry.is_file() or not validation.is_file():continue
            if _read(validation)!=row.get('native_fit'):continue
            adopted=dict(row,diagnostic_reused=True,diagnostic_source=str(path),diagnostic_sha256=_sha(path),
                reuse_binding=binding,candidate_geometry_sha256=_sha(geometry),current_stage1_module_hashes=_stage_hashes())
            result.append(adopted)
    return result


def _ocr(cache,artwork):
    expected=artwork['sha256'];source=Path(cache['source_case'])/'artwork'/f"artwork_ocr_{artwork['attempt']:02d}.json"
    if source.is_file():
        record=_read(source)
        if record.get('artwork_sha256',expected)==expected and _sha(artwork['path'])==expected:
            return dict(record,artwork_sha256=expected,source_ocr_path=str(source),source_ocr_sha256=_sha(source))
    executable=shutil.which('tesseract') or 'C:/Program Files/Tesseract-OCR/tesseract.exe'
    try:
        result=subprocess.run([executable,artwork['path'],'stdout','--psm','11','tsv'],capture_output=True,text=True,encoding='utf-8',errors='replace',check=True,timeout=60)
        detections=[]
        for record in csv.DictReader(result.stdout.splitlines(),delimiter='\t'):
            text=(record.get('text') or '').strip();confidence=float(record.get('conf') or -1)
            if confidence>=70 and re.search(r'[A-Za-z]{3,}|\d{2,}',text):
                detections.append(dict(text=text,confidence=confidence,box=[int(record[k]) for k in ('left','top','width','height')]))
        return dict(status='passed' if not detections else 'review_required',artwork_sha256=expected,detections=detections,api_calls=0)
    except Exception as error:
        return dict(status='not_checked',artwork_sha256=expected,detections=[],error=str(error),api_calls=0)


def _independent_verified(row,cache,artwork):
    selected=row.get('validated_candidate_folder')
    if not selected:return None
    folder=Path(selected);proof_path=folder/'independent_pixel_validation.json'
    if not proof_path.is_file():return None
    proof=_read(proof_path)
    if (proof.get('source_svg_sha256')==cache['source_svg_sha256'] and proof.get('artwork_sha256')==artwork['sha256']
            and proof.get('final_svg_sha256')==_sha(folder/'final_infographic.svg')
            and proof.get('final_png_sha256')==_sha(folder/'final_infographic.png')):
        return proof
    return None


def _fresh_cpu(cache,artwork,outdir):
    modules=_frozen_modules();native=modules['native'];folder=Path(outdir)/f"attempt_{artwork['attempt']:02d}_floor_15"
    with modules['base'].exact_raster_cache(native.e):
        fitted=native.fit_artwork(artwork['path'],cache['prepared_dir'],folder,FLOOR,allow_relaxation=True)
    independent=None;selected=None
    if fitted.get('passed'):
        synced=folder.with_name(folder.name+'_ink')
        sync=modules['ink'].synchronize_ink(cache['source_svg'],folder,synced,artwork['path'],target_ratio=9.,quantitative_target_ratio=9.)
        if sync.get('passed') or sync.get('status')=='passed':
            independent=modules['independent'].validate_fit(synced,cache['source_svg'],artwork['path'])
            if independent.get('passed'):selected=str(synced)
    return dict(attempt=artwork['attempt'],relaxation=FLOOR,artwork_path=artwork['path'],artwork_sha256=artwork['sha256'],
        source_svg_sha256=cache['source_svg_sha256'],fit_dir=str(folder),native_fit=fitted,
        independent_validation=independent,validated_candidate_folder=selected,diagnostic_reused=False,
        unresolved_components=fitted.get('unresolved_components',[r['component_id'] for r in fitted.get('failures',[])]),api_calls=0)


def classify(unresolved_count):
    if unresolved_count==0:return 'native_cpu_export'
    if unresolved_count in (1,2):return 'single_seam_rescue'
    return 'escalate_to_route_b'


def evaluate_cached(cache,outdir,source_run,diagnostic_roots=None):
    """Evaluate both cached paintings at the .15 floor, with zero API calls."""
    outdir=Path(outdir);outdir.mkdir(parents=True,exist_ok=True)
    if _sha(cache['source_svg'])!=cache['source_svg_sha256']:raise ValueError('Canonical source digest mismatch.')
    prepared=Path(cache['prepared_dir']);source_boxes=_read(prepared/'structural_layout.json')['boxes']
    roots=list(diagnostic_roots or [])
    if not roots:
        roots=[Path(source_run).parent/'automatic_20_cases_20261126_run06']
    reusable=[r for root in roots for r in _verified_rows(cache,root)]
    candidates=[]
    for artwork in cache['artworks']:
        if _sha(artwork['path'])!=artwork['sha256']:raise ValueError('Cached painting digest mismatch.')
        row=next((r for r in reusable if r['attempt']==artwork['attempt']),None)
        row=row or _fresh_cpu(cache,artwork,outdir/'cpu_fitting')
        ocr=_ocr(cache,artwork);proof=_independent_verified(row,cache,artwork)
        unresolved=list(dict.fromkeys(row.get('unresolved_components') or []))
        if not unresolved and not (proof and proof.get('passed')):
            # A global packing or independent-pixel failure is not a zero-fail
            # native pass merely because it omitted local unresolved IDs.
            unresolved=list(source_boxes)
        unknown=set(unresolved)-set(source_boxes)
        if unknown:raise ValueError('CPU diagnostics reference unknown canonical components.')
        # Union function comes from the stdlib-only router, without importing
        # any historical workflow or model module.
        route_module=_load('_unified_route_a_geometry_router',HERE/'router.py')
        manifest=_read(prepared/'canonical_manifest.json');canvas=manifest['canvas']
        area=route_module.union_area([source_boxes[k] for k in unresolved],canvas['width'],canvas['height'])
        candidates.append(dict(artwork=artwork,row=row,ocr=ocr,ocr_clean=ocr.get('status')=='passed' and not ocr.get('detections'),
            unresolved=unresolved,unresolved_component_count=len(unresolved),target_pixel_union_area=area,
            independent_validation=proof))
    selected=min(candidates,key=lambda r:(r['unresolved_component_count'],not r['ocr_clean'],r['target_pixel_union_area'],r['artwork']['attempt']))
    decision=classify(selected['unresolved_component_count'])
    result=dict(schema='riskscribe.unified.route_a_cpu.v1',case_id=cache['case_id'],font_floor_relaxation=FLOOR,
        candidates=candidates,selected=selected,selected_attempt=selected['artwork']['attempt'],
        unresolved_components=selected['unresolved'],unresolved_component_count=selected['unresolved_component_count'],
        decision=decision,api_calls=0,full_page_generations=0,visual_reviews=0,
        selection_order=['unresolved_component_count','ocr_clean','target_pixel_union_area','attempt'])
    _save(outdir/'route_a_cpu.json',result);return result


def inplace_plan(cache):
    """Unscaled original geometry using the expanded-compositor plan ABI."""
    prepared=Path(cache['prepared_dir']);manifest=_read(prepared/'canonical_manifest.json')
    audit=_read(prepared/'source_geometry_audit.json')['components'];width=manifest['canvas']['width'];height=manifest['canvas']['height']
    components=[]
    for row in audit:
        box=list(row['actual_ink_bbox']);x,y,w,h=box
        quiet=[max(0,x-28),max(0,y-28),min(width,x+w+28)-max(0,x-28),min(height,y+h+28)-max(0,y-28)]
        components.append(dict(component_id=row['component_id'],role=row['role'],original_ink_box=box,source_box=row['box'],
            native_content_sha256=row['native_content_sha256'],box=box,new_box=box,translation=[0,0],scale=1.,quiet_box=quiet,in_scenic_sky=False))
    return dict(schema='riskscribe.unified.inplace_layout.v1',width=width,height=height,original_width=width,original_height=height,
        stage_mode='immersive_in_place',scene_side=None,scenic_box=[0,0,0,0],scenic_fraction=0.,
        components=components,quiet_footprints=[dict(component_id=r['component_id'],role=r['role'],box=r['quiet_box']) for r in components],
        canonical_title=manifest['title'],canonical_component_count=len(components),canonical_chart_count=sum(r['role']=='chart' for r in components),
        canonical_content_hash=_read(prepared/'structural_layout.json')['content_sha256'],source_svg_sha256=cache['source_svg_sha256'],
        echo_zones=[],source_relations=[],outer_margin=28,native_component_gap=0,api_calls=0,
        diagnostics=dict(passed=True,passive=True,export_veto=False,no_chart_or_glyph_scaling=True))


def _rescue_plan(cache,selected,outdir):
    modules=_frozen_modules();folder=Path(outdir)/'source_enriched_fit'
    with modules['base'].exact_raster_cache(modules['native'].e):
        modules['enrichment'].fit_artwork(selected['artwork']['path'],cache['prepared_dir'],folder,FLOOR,allow_relaxation=True)
    ocr_targets=[dict(component_id=f'ocr_{i:03d}',box=r['box'],text=r.get('text','')) for i,r in enumerate(selected['ocr'].get('detections',[]))]
    return modules['planner'].plan_rescue(cache['prepared_dir'],folder,selected['unresolved'],ocr_targets=ocr_targets,
        allow_additional_repairs=True,compact_targets=True)


def _prepare(cache,selected,plan,outdir):
    return _frozen_modules()['seam'].prepare_rescue(selected['artwork']['path'],plan['unresolved'],plan['passing'],
        Path(outdir)/'seam/preparation',_read(cache['art_direction_path']),ocr_targets=plan.get('ocr_targets',[]),bridge_gap_pixels=45)


def _compose_seam(selected,preparation,edited,outdir):
    return _frozen_modules()['seam'].compose_rescue(selected['artwork']['path'],preparation['seeded_artwork_path'],
        edited['artwork_path'],preparation,Path(outdir)/'seam/rescued_artwork.png')


def _copy_native_pass(selected,outdir):
    """Retain the actual validated bounded reflow when no repair is needed."""
    origin=Path(selected['row']['validated_candidate_folder']);outdir=Path(outdir)
    outdir.mkdir(parents=True,exist_ok=True)
    for name in ('final_infographic.svg','final_infographic.png','fit_plan.json','validation_report.json',
                 'browser_validation.json','independent_pixel_validation.json'):
        shutil.copyfile(origin/name,outdir/name)
    artwork=outdir/'artwork.png';shutil.copyfile(selected['artwork']['path'],artwork)
    proof=selected['independent_validation'];browser=_read(outdir/'browser_validation.json')
    # The new copied receipt records both immutable source and retained final
    # paths. It does not overwrite the historical validator receipt.
    return dict(final_png_path=str(outdir/'final_infographic.png'),final_svg_path=str(outdir/'final_infographic.svg'),
        artwork_path=str(artwork),diagnostics=dict(canonical=dict(passed=bool(proof.get('complete_source_metadata_unchanged')),
            passive=True,export_veto=False),chromium=dict(passed=bool(browser.get('passed')),passive=True,export_veto=False),
            wcag=dict(passed=bool(proof.get('passed')),passive=True,export_veto=False)),
        validated_native_fit_reused=True,validated_native_fit_origin=str(origin),
        api_calls=0,vlm_reviews=0,exported=True,export_veto=False)


def _fit_rescued(cache,selected,rescue,artwork,outdir):
    """Repeat bounded native fitting and independent validation after the edit."""
    modules=_frozen_modules();folder=Path(outdir)/'stage2_native_floor_15'
    policy=modules['native']._policy()
    policy['stage2_surface_overrides']={r['component_id']:r['box'] for r in rescue['unresolved']}
    with modules['base'].exact_raster_cache(modules['native'].e):
        fitted=modules['enrichment'].fit_artwork(artwork,cache['prepared_dir'],folder,FLOOR,policy=policy,allow_relaxation=True)
    if not fitted.get('passed'):return None
    synced=folder.with_name(folder.name+'_ink')
    sync=modules['ink'].synchronize_ink(cache['source_svg'],folder,synced,artwork,target_ratio=9.,quantitative_target_ratio=9.)
    if not (sync.get('passed') or sync.get('status')=='passed'):return None
    proof=modules['independent'].validate_fit(synced,cache['source_svg'],artwork)
    if not proof.get('passed'):return None
    adjusted=dict(selected,row=dict(selected['row'],validated_candidate_folder=str(synced)),
        artwork=dict(selected['artwork'],path=str(artwork),sha256=_sha(artwork)),independent_validation=proof)
    return _copy_native_pass(adjusted,Path(outdir)/'final')


def execute(cache,outdir,diagnostic,masked_edit_callback,compose_callback):
    """At most one masked callback; no regeneration after an attempted edit.

    ``compose_callback`` accepts cache/plan/artwork/outdir/art_direction keyword
    arguments and always exports while retaining passive validation warnings.
    ``masked_edit_callback`` accepts cache/preparation/prompt/outdir/native_size.
    """
    outdir=Path(outdir);outdir.mkdir(parents=True,exist_ok=True)
    selected=diagnostic['selected'];count=int(diagnostic['unresolved_component_count'])
    dispatch=outdir/'masked_dispatch.json'
    prior_dispatch=dispatch.exists()
    if count>=3 and not prior_dispatch:
        return dict(status='escalate_to_route_b',decision='escalate_to_route_b',api_calls=0,new_masked_edits=0,reason='three_or_more_raw_unresolved_components')
    plan=inplace_plan(cache);original=selected['artwork']['path'];direction=_read(cache['art_direction_path'])
    warnings=[];calls=0;artwork=original;rescue=None;validated_rescue=None
    if count>=3 and prior_dispatch:
        warnings.append(dict(code='prior_masked_dispatch_forbids_route_b_regeneration',
            message='A masked job was already attempted; retain CPU composition with no additional image call.',no_more_model_calls=True))
    if count in (1,2):
        rescue_path=outdir/'rescue_plan.json'
        rescue=_read(rescue_path) if prior_dispatch and rescue_path.is_file() else _rescue_plan(cache,selected,outdir)
        _save(rescue_path,rescue)
        if rescue.get('status')!='planned' or len(rescue.get('unresolved',[]))>=3:
            if not prior_dispatch:
                return dict(status='escalate_to_route_b',decision='escalate_to_route_b',api_calls=0,new_masked_edits=0,
                    reason='joint_plan_requires_three_or_more_or_is_infeasible',rescue_plan=rescue)
            warnings.append(dict(code='prior_masked_dispatch_forbids_joint_escalation',
                message='A masked edit was previously attempted; incompatible joint geometry is now a passive CPU fallback.',no_more_model_calls=True))
            result=compose_callback(cache=cache,plan=plan,artwork=original,outdir=outdir/'final',art_direction=direction)
            receipt=dict(status='completed',decision='single_seam_rescue',completion_route='route_a_passive_export',
                api_calls=1,new_masked_edits=0,new_api_calls_this_invocation=0,historical_masked_edits=1,
                full_page_generations=0,visual_reviews=0,final=result,final_exported=True,passive_warnings=warnings)
            _save(outdir/'route_a_execution.json',receipt);return receipt
        try:
            preparation=_prepare(cache,selected,rescue,outdir)
            if dispatch.exists():
                previous=_read(dispatch)
                if previous.get('status')!='completed':
                    raise RuntimeError('A prior masked dispatch is failed or uncertain; no second callback is allowed.')
                edited=previous['edited'];calls=0
            else:
                # Exclusive create persists the budget before entering a
                # callback, including a callback that raises after dispatch.
                with dispatch.open('x',encoding='utf-8') as handle:
                    json.dump(dict(status='started',maximum_masked_callbacks=1,full_page_generations=0),handle)
                calls=1
                prompt='Blend only the supplied outer seam into organic watercolor parchment with the surrounding scene. Preserve protected native reading cores and all outside pixels. Zero text, numbers, UI borders, halos, duplicated objects, or cut-off figures.'
                edited=masked_edit_callback(cache=cache,preparation=preparation,prompt=prompt,outdir=outdir/'seam/edit',native_size=(plan['width'],plan['height']))
                _save(dispatch,dict(status='completed',maximum_masked_callbacks=1,edited=edited,full_page_generations=0))
            composition=_compose_seam(selected,preparation,edited,outdir)
            if not composition.get('identity_proof',{}).get('passed'):raise ValueError('Seam pixel-ownership diagnostic failed.')
            artwork=composition['output_path']
            validated_rescue=_fit_rescued(cache,selected,rescue,artwork,outdir)
            if validated_rescue is None:
                warnings.append(dict(code='stage2_native_cpu_safeguard',message='Surgical native reflow remains tight; use nonblocking component composition.',no_more_model_calls=True))
        except Exception as error:
            warnings.append(dict(code='single_masked_rescue_fallback',message=str(error),no_more_model_calls=True))
            if dispatch.exists() and _read(dispatch).get('status')=='started':
                _save(dispatch,dict(status='failed_or_uncertain',maximum_masked_callbacks=1,error=str(error),no_retry=True,full_page_generations=0))
            artwork=original
    if validated_rescue is not None:
        result=validated_rescue
    elif count==0 and selected.get('independent_validation',{}).get('passed') and selected['row'].get('validated_candidate_folder'):
        result=_copy_native_pass(selected,outdir/'final')
    else:
        result=compose_callback(cache=cache,plan=plan,artwork=artwork,outdir=outdir/'final',art_direction=direction)
    checks=result.get('diagnostics',{})
    validated=all(checks.get(key,{}).get('passed') for key in ('canonical','chromium','wcag'))
    receipt=dict(status='completed',decision='native_cpu_export' if count==0 else 'single_seam_rescue',
        completion_route=('stage1_native_pass' if count==0 else 'stage2_seam_rescue_pass') if validated and not warnings else 'route_a_passive_export',
        api_calls=1 if dispatch.exists() else 0,new_masked_edits=calls,
        new_api_calls_this_invocation=calls,historical_masked_edits=(1 if dispatch.exists() else 0)-calls,
        api_count_basis='Durable masked callback dispatch ledger; transport retries forbidden; no physical HTTP count claimed.',
        full_page_generations=0,visual_reviews=0,
        final=result,passive_warnings=warnings,final_exported=True,all_passive_diagnostics_passed=validated,
        canonical_source_svg_sha256=cache['source_svg_sha256'],selected_attempt=selected['artwork']['attempt'])
    _save(outdir/'route_a_execution.json',receipt);return receipt
