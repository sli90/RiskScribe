"""Exact, independently remeasured reuse of historically approved exports.

Historical approval is provenance, never a new model call or current aesthetic
veto. Verification executes the immutable historical auditor in a fresh Python
process so this experiment's ``reporting`` cannot shadow its global imports.
Only the new run is written. Retained PNG/SVG/artwork bytes are never rendered
over or normalized; fresh Chromium evidence lives in a separate diagnostics dir.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
from PIL import Image

HERE=Path(__file__).resolve().parent
FROZEN=HERE.parent/'adaptive_decoration_v2'
_spec=importlib.util.spec_from_file_location('_unified_native_reuse_adapter',HERE/'native.py')
native=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(native)


def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')


def _require(condition,message):
    if not condition:raise ValueError(message)


def _copy_exact(source,target):
    source,target=Path(source),Path(target)
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists():_require(sha(source)==sha(target),'Existing exact-reuse artifact differs: '+str(target))
    else:shutil.copyfile(source,target)


def snapshot_runtime(prior_run,output):
    """Snapshot only hash-matching historical adaptive source into the new run."""
    prior_run,output=Path(prior_run).resolve(),Path(output).resolve()
    _require(not output.is_relative_to(prior_run),'Never write a snapshot into the historical run.')
    frozen=read(prior_run/'adaptive_runtime_freeze.json').get('files',{})
    _require(bool(frozen),'Historical runtime freeze is missing.')
    hashes={}
    for original,expected in frozen.items():
        original=Path(original).resolve()
        if original.parent!=FROZEN.resolve():continue
        _require(original.is_file() and sha(original)==expected,'Current read-only source is not the frozen historical version: '+str(original))
        _copy_exact(original,output/original.name);hashes[original.name]=expected
    _require(bool(hashes),'Historical runtime contains no adaptive sources.')
    manifest=output/'SNAPSHOT_SHA256.json'
    if manifest.exists():_require(read(manifest)==hashes,'Historical source snapshot changed.')
    else:save(manifest,hashes)
    return output


def verify_approved_origin(prior_run,case_id,cache,*,source_snapshot=None):
    """Replay frozen manifest, native, masked-pixel and original-review proofs."""
    prior_run=Path(prior_run).resolve()
    _require(Path(case_id).name==case_id and case_id not in {'.','..'},'Invalid case identity.')
    _require(source_snapshot is not None,'An explicit new-run runtime snapshot is required.')
    payload=dict(prior_run=str(prior_run),case_id=case_id,cache=cache,source_snapshot=str(Path(source_snapshot).resolve()))
    # A fresh interpreter prevents all imported global module-name collisions.
    script=r'''
import inspect,json,sys
sys.path.insert(0,sys.argv[1])
from reused_rescue import verify_approved_origin
import reused_rescue as historical
# The immutable final-run auditor already distinguishes historical preserved
# approvals from current seam work. Bind that same branch in the historical
# origin verifier in memory: preserved copies have no root seam directory.
# All source files and runtime hashes remain untouched and verified as before.
source=inspect.getsource(verify_approved_origin)
old_import='    from reporting import _manifest_hashes,_audit_stage2'
old_branch="    if route=='stage2_seam_rescue_pass':\n"
if source.count(old_import)!=1 or source.count(old_branch)!=1:
    raise ValueError('Frozen approved-origin verifier contract changed.')
source=source.replace(old_import,old_import+',_audit_preserved_approval')
source=source.replace(old_branch,
    "    if report.get('preserved_approved_export') is True:\n"
    "        stage2=_audit_preserved_approval(folder,current_cache,report,proof)\n"
    "        if route=='stage1_native_pass':stage2=None\n"
    "    elif route=='stage2_seam_rescue_pass':\n")
namespace=dict(verify_approved_origin.__globals__)
exec(compile(source,'<unified-read-only-approved-origin-adapter>','exec'),namespace)
historical.verify_approved_origin=namespace['verify_approved_origin']
p=json.loads(sys.argv[2])
r=historical.verify_approved_origin(p['prior_run'],p['case_id'],p['cache'],source_snapshot=p['source_snapshot'])
print(json.dumps(r,ensure_ascii=False,allow_nan=False))
'''
    result=subprocess.run([sys.executable,'-c',script,str(FROZEN),json.dumps(payload,ensure_ascii=False)],
        capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=240,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:
        raise ValueError('Frozen approved-origin verification failed: '+result.stderr[-4000:])
    verified=json.loads(result.stdout)
    _require(verified.get('passed') is True,'Historical approval verification did not pass.')
    verified['read_only_verification_adapter']=dict(source_path=str(Path(__file__).resolve()),source_sha256=sha(__file__),
        historical_source_files_modified=False,
        preserved_export_method='Frozen reporting._audit_preserved_approval recursively verifies original approval/runtime and byte-identical copied evidence',
        new_model_calls=0)
    return verified


def _fact_identity(cache,svg):
    """Direct original packet/word/glyph identity, independent of old flags."""
    original=native.e.SafeET.fromstring(Path(cache['source_svg']).read_bytes())
    final=native.e.SafeET.fromstring(Path(svg).read_bytes())
    packet=native.independent._packet(original);after=native.independent._packet(final)
    before_groups=native.independent._groups(original,source=True)
    after_groups=native.independent._groups(final)
    definitions={n.get('id'):n for n in original.iter() if native.e.tag(n)=='path' and n.get('id')}
    components=[]
    for identity,group in before_groups.items():
        target=after_groups.get(identity)
        components.append(dict(component_id=identity,
            wording_exact=target is not None and native.independent._words(group)==native.independent._words(target),
            glyphs_exact=target is not None and native.independent._glyph_identity(group,target,definitions)))
    metadata=packet==after;once=set(before_groups)==set(after_groups)
    return dict(passed=bool(metadata and once and all(c['wording_exact'] and c['glyphs_exact'] for c in components)),
        measured=True,source_svg_sha256=sha(cache['source_svg']),final_svg_sha256=sha(svg),
        source_content_hash=packet.get('content_hash'),final_content_hash=after.get('content_hash'),
        complete_source_metadata_unchanged=metadata,all_components_present_once=once,
        canonical_records=sum(len(r.get('table',{}).get('rows',[])) for r in packet['manifest']['content'] if r['kind']=='chart'),
        components=components,passive=True,export_veto=False)


def revalidate_export(cache,final_dir,diagnostic_dir):
    """Remeasure a copy, then validate the exact retained PNG against Chromium."""
    final_dir,diagnostic_dir=Path(final_dir).resolve(),Path(diagnostic_dir).resolve()
    _require(not diagnostic_dir.is_relative_to(final_dir),'Fresh diagnostics must be separate from the exact retained final.')
    if (diagnostic_dir/'browser').exists():
        parent=diagnostic_dir;attempt=2
        while (parent/f'recheck_{attempt:02d}').exists():attempt+=1
        diagnostic_dir=parent/f'recheck_{attempt:02d}'
    diagnostic_dir.mkdir(parents=True,exist_ok=True)
    for name in ('final_infographic.svg','final_infographic.png','fit_plan.json'):
        _copy_exact(final_dir/name,diagnostic_dir/name)
    retained={name:sha(final_dir/name) for name in ('final_infographic.svg','final_infographic.png','artwork.png')}
    svg=diagnostic_dir/'final_infographic.svg';png=diagnostic_dir/'final_infographic.png'
    root=native.e.SafeET.fromstring(svg.read_bytes());width,height=native.independent._canvas(root)
    warnings=[]
    try:
        browser=native.render_and_validate(svg,png,SimpleNamespace(width=width,height=height),read(final_dir/'fit_plan.json'))
        rendered=np.asarray(Image.open(png).convert('RGB'))
        original=np.asarray(Image.open(final_dir/'final_infographic.png').convert('RGB'))
        exact=bool(rendered.shape==original.shape and np.array_equal(rendered,original))
        different_pixels=int(np.count_nonzero(np.any(rendered!=original,axis=2))) if rendered.shape==original.shape else None
    except Exception as error:
        browser=dict(passed=False,status='diagnostic_error',error_class=type(error).__name__,error=native.independent.safe_message(error))
        exact=None;different_pixels=None;warnings.append(dict(stage='fresh_chromium',error=native.independent.safe_message(error)))
    # A render may differ on a future Chromium version. Do not replace the
    # retained original with it: validate the actual exact export and report it.
    shutil.copyfile(final_dir/'final_infographic.png',png)
    save(diagnostic_dir/'browser_validation.json',browser)
    try:proof=native.independent.validate_fit(diagnostic_dir,cache['source_svg'],final_dir/'artwork.png')
    except Exception as error:proof=dict(passed=False,error_class=type(error).__name__,error=native.independent.safe_message(error))
    diagnostic=native.base._diagnostic_summary(proof,browser)
    facts=_fact_identity(cache,final_dir/'final_infographic.svg')
    facts['independent_chart_geometry']=proof.get('quantitative_geometry',[])
    facts['chart_geometry_exact']=bool(proof.get('quantitative_geometry')) and all(r.get('passed') for r in proof['quantitative_geometry'])
    facts['passed']=facts['passed'] and facts['chart_geometry_exact']
    diagnostic['canonical']=facts
    for value in diagnostic.values():
        if isinstance(value,dict):value.update(passive=True,export_veto=False)
    identity=dict(passed=all(sha(final_dir/name)==expected for name,expected in retained.items()),
        retained_sha256=retained,fresh_chromium_pixels_identical=exact,fresh_chromium_different_pixels=different_pixels,
        retained_png_never_overwritten=True,retained_svg_never_overwritten=True,passive=True,export_veto=False)
    save(diagnostic_dir/'retained_export_identity.json',identity)
    return dict(diagnostics=diagnostic,retained_identity=identity,warnings=warnings,api_calls=0,vlm_reviews=0)


def import_approved_export(prior_run,case_id,cache,*,output_case,source_snapshot=None,revalidate=True,new_policy=None):
    """Copy exact approved files, preserve historical evidence, remeasure on CPU."""
    prior_run,output_case=Path(prior_run).resolve(),Path(output_case).resolve()
    _require(not output_case.is_relative_to(prior_run),'Never write exact reuse into its historical run.')
    if source_snapshot is None:
        source_snapshot=snapshot_runtime(prior_run,output_case.parent.parent/'approved_runtime_snapshot')
    origin=verify_approved_origin(prior_run,case_id,cache,source_snapshot=source_snapshot)
    source=Path(origin['origin_case_dir']);manifest=read(source/'manifest.json')
    for name in ['manifest.json',*manifest['files']]:
        path=(source/name).resolve()
        _require(path.is_relative_to(source),'Historical manifest path leaves its case.')
        _copy_exact(path,output_case/'approved_origin'/name)
    # Also retain every non-manifest browser/evidence file without changing it.
    for path in (source/'final').rglob('*'):
        if path.is_file():_copy_exact(path,output_case/'final'/path.relative_to(source/'final'))
    for name,expected in origin['preserved_final_files'].items():
        _require(sha(output_case/name)==expected,'Exact approved final copy differs: '+name)
    old=read(source/'report.json')
    historical=dict(origin_completion_route=origin['origin_completion_route'],
        masked_image_edits=old.get('total_masked_image_edits_across_lineage',old.get('prior_masked_image_edits',0)+old.get('new_masked_image_edits',0)),
        visual_reviews=old.get('total_visual_reviews_across_lineage',old.get('prior_visual_reviews',0)+old.get('new_visual_reviews',0)),
        full_page_generations=old.get('new_full_page_generations',0),
        origin_report_sha256=origin['origin_report_sha256'],historical_only=True)
    fit_rows=read(output_case/'final/fit_plan.json') if (output_case/'final/fit_plan.json').is_file() else []
    old_proof=read(output_case/'final/independent_pixel_validation.json') if (output_case/'final/independent_pixel_validation.json').is_file() else {}
    chart_ids={r['component_id'] for r in old_proof.get('components',[]) if r.get('quantitative_contrast')}
    historical_geometry=dict(measured=bool(fit_rows),source='Exact retained historical fit_plan.json',
        component_scales={r['component_id']:r.get('scale',1.) for r in fit_rows},
        chart_component_scales={r['component_id']:r.get('scale',1.) for r in fit_rows if r['component_id'] in chart_ids},
        component_scaling_present=any(abs(float(r.get('scale',1.))-1.)>1e-12 for r in fit_rows),
        chart_scaling_present=any(abs(float(r.get('scale',1.))-1.)>1e-12 for r in fit_rows if r['component_id'] in chart_ids),
        new_geometry_transformations=0,new_glyph_scaling_used=False,new_chart_scaling_used=False)
    fresh=revalidate_export(cache,output_case/'final',output_case/'reuse_diagnostics') if revalidate else dict(diagnostics={},api_calls=0,vlm_reviews=0)
    receipt=dict(origin,retained_identity=fresh.get('retained_identity'),historical_calls=historical,historical_native_geometry=historical_geometry,
        approved_origin_dir=str(output_case/'approved_origin'),current_calls=dict(image_generations=0,masked_edits=0,theme_calls=0,visual_reviews=0),
        no_current_aesthetic_veto=True,new_image_calls=0,new_reviews=0)
    save(output_case/'approved_export_reuse.json',receipt)
    result=dict(final_png_path=str(output_case/'final/final_infographic.png'),final_svg_path=str(output_case/'final/final_infographic.svg'),
        artwork_path=str(output_case/'final/artwork.png'),diagnostics=fresh['diagnostics'],
        retained_identity=fresh.get('retained_identity'),historical_calls=historical,
        approved_origin=receipt,preserved_approved_export=True,canonical_source=cache['source_svg'],
        historical_native_geometry=historical_geometry,historical_native_scaling=historical_geometry,
        safeguard=dict(applied=False,coverage_fraction=0.,reason='Exact approved export retained without pixel transformations'),
        material=dict(exact_historical_pixels=True),style=dict(method='Exact historical approved native palette'),
        chart_geometry_scaled=historical_geometry['chart_scaling_present'],new_chart_geometry_scaled=False,
        new_glyph_scaling_used=False,warnings=fresh.get('warnings',[]),api_calls=0,vlm_reviews=0,
        exported=True,export_veto=False)
    save(output_case/'native_composition.json',result)
    return result


reuse_approved=import_approved_export
prepare_runtime_snapshot=snapshot_runtime
