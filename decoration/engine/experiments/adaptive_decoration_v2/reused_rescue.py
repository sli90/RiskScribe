"""Import a prior rescued painting and its independently validated native fit.

This is read-only reuse, never aesthetic approval. A new final-composite review
is still required before export. No image or language-model client is imported.
"""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import shutil
import zipfile

import numpy as np
from PIL import Image

from provenance import read,write,sha,verify_origin_runtime
from cached_seam import reuse_cached_seam,CachedSeamError

HERE=Path(__file__).resolve().parent
NATIVE_FILES=('final_infographic.png','final_infographic.svg','fit_plan.json','validation_report.json',
              'browser_validation.json','independent_pixel_validation.json')
FITTER_FILES=('adaptive_native.py','adaptive_surface_detection.py','adaptive_surface_pockets.py')


def _require(condition,message):
    if not condition:raise CachedSeamError(message)


def _record(path,files,expected=None):
    path=Path(path).resolve()
    _require(path.is_file(),'Missing reused rescue evidence: '+str(path))
    actual=sha(path)
    _require(expected is None or actual==expected,'Reused rescue evidence changed: '+str(path))
    files[str(path)]=actual
    return read(path)


def _artifact(path,expected,files):
    path=Path(path).resolve();_require(path.is_file() and sha(path)==expected,'Reused artifact hash differs: '+str(path))
    files[str(path)]=expected


def _copy_exact(source,target):
    source,target=Path(source),Path(target);target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists():_require(sha(source)==sha(target),'Previously imported rescue evidence changed: '+str(target))
    else:shutil.copyfile(source,target)


def _pixels(comp,prep,files):
    """Replay the full-resolution seam composite, independently of its flags."""
    for key,value in prep['artifact_sha256'].items():_artifact(prep[key],value,files)
    for key,hash_key in (('original_artwork_path','original_artwork_sha256'),('seeded_artwork_path','seeded_artwork_sha256'),
                         ('model_candidate_path','model_candidate_sha256'),('output_path','output_sha256')):
        _artifact(comp[key],comp[hash_key],files)
    _require(comp['original_artwork_sha256']==prep['original_artwork_sha256'] and
             comp['seeded_artwork_sha256']==prep['artifact_sha256']['seeded_artwork_path'],'Composition differs from prior preparation.')
    rgb=lambda path:np.array(Image.open(path).convert('RGB'))
    mask=lambda key:np.array(Image.open(prep[key]).convert('L'))
    original,seed,candidate,result=[rgb(comp[key]) for key in ('original_artwork_path','seeded_artwork_path','model_candidate_path','output_path')]
    core,passing,seed_mask,allowed=[mask(key)>0 for key in ('core_mask_path','passing_mask_path','seed_mask_path','allowed_union_path')]
    edit=mask('edit_mask_path');api=np.array(Image.open(prep['api_mask_path']).convert('RGBA'))
    _require(original.shape==seed.shape==candidate.shape==result.shape and all(m.shape==original.shape[:2] for m in (core,passing,seed_mask,allowed,edit)),
             'Prior rescued image/mask dimensions differ.')
    _require(not edit[core|passing].any() and not seed_mask[passing].any() and not allowed[passing].any() and
             np.array_equal(allowed,seed_mask|(edit>0)) and np.array_equal(api[...,3],255-edit),'Prior mask ownership is not exact.')
    alpha_path=comp.get('effective_composite_alpha_path')
    _require(alpha_path,'A reusable rescue must record its exact composite alpha.')
    _artifact(alpha_path,comp['effective_composite_alpha_sha256'],files)
    effective=np.array(Image.open(alpha_path).convert('L'))
    _require(effective.shape==edit.shape and not (effective>edit).any() and not effective[core|passing|~allowed].any(),
             'Prior effective blend exceeds its API edit permission.')
    base=original.copy();base[seed_mask]=seed[seed_mask];alpha=effective.astype(np.float32)[...,None]/255.
    replay=np.rint(base.astype(np.float32)*(1-alpha)+candidate.astype(np.float32)*alpha).astype(np.uint8)
    replay[core]=seed[core];replay[passing]=original[passing];replay[~allowed]=original[~allowed]
    _require(np.array_equal(replay,result) and np.array_equal(result[~allowed],original[~allowed]) and
             np.array_equal(result[passing],original[passing]) and np.array_equal(result[core],seed[core]),
             'Prior rescued painting fails exact composition/pixel ownership replay.')
    return dict(passed=True,exact_composite_replayed=True,changed_pixels_outside_repair_union=0,
                changed_passing_region_pixels=0,core_pixels_different_from_preseed=0)


def import_artwork_and_fit(prior_run,diagnostics,case_id,current_cache,*,output_case=None,require_current_mask=False):
    """Return a hash-bound rescued painting plus its prior validated native fit.

    ``output_case`` copies provenance JSON/log bytes to the conventional new-run
    locations. Returned PNG/SVG and artifact paths remain the originals, so no
    old request, proof, painting, or source is rewritten or relocated.
    """
    prior_run,diagnostics=Path(prior_run).resolve(),Path(diagnostics).resolve()
    _require(Path(case_id).name==case_id and case_id not in ('.','..'),'Invalid rescue case identity.')
    folder=prior_run/'cases'/case_id;files={}
    plan=_record(folder/'rescue_plan.json',files)
    prep=_record(folder/'seam_preparation.json',files)
    comp=_record(folder/'seam_rescue/composite_receipt.json',files)
    _require(prep.get('status')=='prepared' and comp.get('status')=='composed_artwork_only','Prior rescue preparation/composition is incomplete.')
    _require(current_cache.get('case_id',case_id)==case_id and plan.get('proof',{}).get('source_svg_sha256')==current_cache['source_svg_sha256'],
             'Prior rescue belongs to another canonical source SVG.')
    artwork=next((row for row in current_cache['artworks'] if row['sha256']==prep['original_artwork_sha256']),None)
    _require(artwork and artwork['attempt']==plan['source_attempt'],'Prior rescue does not use one of the current exact cached paintings.')
    cached=reuse_cached_seam(prior_run,case_id,artwork['path'],plan,output=Path(output_case)/'seam_rescue' if output_case else None,
                            require_current_mask=require_current_mask)
    _require(cached is not None and cached['preparation']==prep and cached['edited']['artwork_sha256']==comp['model_candidate_sha256'],
             'Prior rescue differs from its completed masked edit.')
    files.update(cached['provenance']['source_files'])
    ownership=_pixels(comp,prep,files)
    ocr=_record(folder/'seam_rescue/rescued_ocr.json',files)
    _require(ocr.get('status')=='passed' and not ocr.get('detections') and ocr.get('artwork_sha256')==comp['output_sha256'],
             'Prior rescued background lacks a matching clean OCR result.')
    summary=_record(diagnostics/'SUMMARY.json',files)
    _require(summary.get('status')=='complete' and not summary.get('pending_cases') and summary.get('api_calls')==0,
             'Prior CPU diagnostic batch is incomplete.')
    _require(case_id in summary.get('cases',{}),'Prior CPU diagnostic does not contain this case.')
    row=summary['cases'][case_id]
    _require(row.get('technical_pass') is True and row.get('independent_validation_pass') is True,
             'Prior rescued native fit is not an independent technical pass.')
    for key,value in row.items():
        if key.endswith('_path') and key[:-5]+'_sha256' in row:_artifact(value,row[key[:-5]+'_sha256'],files)
    _require(row['source_svg_sha256']==current_cache['source_svg_sha256'] and row['artwork_sha256']==comp['output_sha256'] and
             row['rescue_plan_sha256']==sha(folder/'rescue_plan.json') and row['composition_receipt_sha256']==sha(folder/'seam_rescue/composite_receipt.json'),
             'Prior CPU proof is bound to different source, rescued artwork, or plan.')
    inputs=_record(row['diagnostic_inputs_path'],files,row['diagnostic_inputs_sha256'])
    for name in FITTER_FILES:
        historical={Path(path).name:value for path,value in inputs['modules'].items()}
        _require(historical.get(name)==sha(HERE/name),'Native fitter changed since the reused independent validation: '+name)
    _require(inputs.get('floor_relaxation',1)<=.15 and inputs.get('artwork_sha256')==comp['output_sha256'] and
             inputs.get('source_svg_sha256')==current_cache['source_svg_sha256'],'Reused fitting policy/source differs.')
    proof=_record(row['independent_proof_path'],files,row['independent_proof_sha256']);fit=Path(row['independent_proof_path']).resolve().parent
    _require(proof.get('passed') is True and proof.get('source_svg_sha256')==current_cache['source_svg_sha256'] and
             proof.get('artwork_sha256')==comp['output_sha256'] and proof.get('complete_source_metadata_unchanged') is True and
             proof.get('all_components_present_once') is True and not proof.get('overlap_pairs') and not proof.get('reading_order_violations'),
             'Reused independent native proof is incomplete.')
    _require(bool(proof.get('components')) and all(component.get('wording_display_strings_exact') and
             component.get('glyph_reference_sequence_and_path_shapes_exact') and component.get('informative_images_preserved')
             for component in proof['components']),'Reused canonical wording/glyph/image proof is incomplete.')
    for name in NATIVE_FILES:
        path=fit/name;_require(path.is_file(),'Validated native fit omits '+name);files[str(path)]=sha(path)
    _require(sha(fit/'final_infographic.png')==proof['final_png_sha256'] and sha(fit/'final_infographic.svg')==proof['final_svg_sha256'],
             'Reused final native PNG/SVG changed after validation.')
    _require(read(fit/'browser_validation.json').get('passed') is True and read(fit/'validation_report.json').get('passed') is True,
             'Reused Chromium/native validation is not a pass.')
    # Bind the independent proof to its frozen original validator, not this
    # revision's art-review/reporting code which intentionally changed.
    receipt=_record(row['diagnostic_receipt_path'],files,row['diagnostic_receipt_sha256'])
    validator=HERE.parent/'automatic_decoration/validation.py'
    _require(receipt.get('original_independent_validator_sha256')==sha(validator),'Independent native validator changed.')
    provenance=dict(schema='riskscribe.reused_rescue_and_native_fit.v1',case_id=case_id,prior_run=str(prior_run),
        diagnostics=str(diagnostics),source_svg_sha256=current_cache['source_svg_sha256'],artwork_sha256=comp['output_sha256'],
        fit_dir=str(fit),source_files=files,ownership_replayed=ownership,api_calls=0,new_image_edits=0,
        previous_visual_approval_inferred=False,final_composite_review_still_required=True,
        prior_visual_review_calls=cached['prior_visual_reviews'],reused_masked_image_edits=1)
    result=dict(artwork_path=comp['output_path'],fit_dir=str(fit),preparation=deepcopy(prep),composition=deepcopy(comp),
        cached_edit=cached,rescue_plan=deepcopy(plan),provenance=provenance,
        font_floor_relaxation=inputs['floor_relaxation'],prior_visual_reviews=cached['prior_visual_reviews'])
    if output_case:
        output=Path(output_case).resolve();_require(not output.is_relative_to(prior_run),'Never import into the prior rescue run.')
        for source,target in ((folder/'rescue_plan.json',output/'rescue_plan.json'),
                              (folder/'seam_preparation.json',output/'seam_preparation.json'),
                              (folder/'seam_rescue/composite_receipt.json',output/'seam_rescue/composite_receipt.json'),
                              (folder/'seam_rescue/rescued_ocr.json',output/'seam_rescue/rescued_ocr.json')):
            _copy_exact(source,target)
        path=output/'reused_rescue.json'
        if path.exists():_require(read(path)==result,'Saved reused rescue import inputs changed.')
        else:write(path,result)
    return result


def verify_approved_origin(prior_run,case_id,current_cache,*,source_snapshot):
    """Verify a complete historical native export without running any model.

    Full manifest hashes, canonical native/Chromium/WCAG proof and the original
    final-composite review are required. A failed rescued background cannot use
    this path. Its historical mask is allowed only as part of an already-passed,
    byte-identical finished export.
    """
    prior_run=Path(prior_run).resolve()
    _require(Path(case_id).name==case_id and case_id not in ('.','..'),'Invalid approved case identity.')
    folder=(prior_run/'cases'/case_id).resolve();files={}
    _require(folder.is_relative_to(prior_run/'cases'),'Approved origin case path leaves its run.')
    manifest=_record(folder/'manifest.json',files)
    report=_record(folder/'report.json',files)
    from reporting import _manifest_hashes,_audit_stage2
    _manifest_hashes(folder,manifest)
    for name,row in manifest['files'].items():_artifact(folder/name,row['sha256'],files)
    route=report.get('completion_route')
    _require(manifest.get('status')==report.get('status')=='completed' and report.get('final_exported') is True and
             route==manifest.get('completion_route') and route in {'stage1_native_pass','stage2_seam_rescue_pass'},
             'Only a completed approved native export can be preserved.')
    _require(report.get('source_svg_sha256')==current_cache['source_svg_sha256'] and
             report.get('source_input_sha256')==current_cache['input_sha256'] and report.get('new_full_page_generations')==0,
             'Approved export belongs to different canonical content or generation policy.')
    _artifact(current_cache['source_svg'],current_cache['source_svg_sha256'],files)
    _artifact(current_cache['input_path'],current_cache['input_sha256'],files)
    proof=_record(folder/'final/independent_pixel_validation.json',files)
    _require(proof.get('passed') is True and proof.get('source_svg_sha256')==current_cache['source_svg_sha256'] and
             proof.get('artwork_sha256')==report.get('artwork_sha256')==sha(folder/'final/artwork.png') and
             proof.get('final_png_sha256')==sha(folder/'final/final_infographic.png') and
             proof.get('final_svg_sha256')==sha(folder/'final/final_infographic.svg'),
             'Approved export differs from its exact independent native proof.')
    _require(proof.get('complete_source_metadata_unchanged') is True and proof.get('all_components_present_once') is True and
             not proof.get('overlap_pairs') and not proof.get('reading_order_violations') and bool(proof.get('components')) and
             all(c.get('wording_display_strings_exact') and c.get('glyph_reference_sequence_and_path_shapes_exact') and
                 c.get('informative_images_preserved') for c in proof['components']),
             'Approved export native wording, records or geometry proof is incomplete.')
    for name in ('browser_validation.json','validation_report.json'):
        _require(read(folder/'final'/name).get('passed') is True,'Approved export lacks passed native/Chromium validation.')
    runtime=verify_origin_runtime(prior_run,source_snapshot);files.update(runtime['source_files'])
    if route=='stage2_seam_rescue_pass':
        stage2=_audit_stage2(folder,current_cache,report,proof)
        reviewer=read(folder/'seam_rescue/visual_review/visual_review_receipt.json')
        expected=runtime['runtime_files'].get(str((HERE/'visual_review.py').resolve()),{}).get('sha256')
        _require(expected and reviewer.get('reviewer_source_sha256')==expected,
                 'Approved final review is not bound to the frozen original reviewer.')
    else:
        _require(proof['artwork_sha256'] in {r['sha256'] for r in current_cache['artworks']},
                 'Approved Stage-1 export did not use an unchanged cached painting.')
        stage2=None
    final_files={p.relative_to(folder).as_posix():sha(p) for p in sorted((folder/'final').iterdir()) if p.is_file()}
    _require({'final/'+name for name in (*NATIVE_FILES,'artwork.png')}<=set(final_files),'Approved export final artifacts are incomplete.')
    return dict(schema='riskscribe.approved_origin_verification.v1',passed=True,case_id=case_id,
        origin_run=str(prior_run),origin_case_dir=str(folder),origin_completion_route=route,
        source_svg_sha256=current_cache['source_svg_sha256'],source_input_sha256=current_cache['input_sha256'],
        artwork_sha256=proof['artwork_sha256'],origin_manifest_path=str(folder/'manifest.json'),
        origin_manifest_sha256=sha(folder/'manifest.json'),origin_report_path=str(folder/'report.json'),
        origin_report_sha256=sha(folder/'report.json'),preserved_final_files=final_files,
        source_snapshot=str(Path(source_snapshot).resolve()),origin_runtime_evidence=runtime,
        source_files=files,stage2_validation=stage2,new_image_calls=0,new_reviews=0)


def import_approved_export(prior_run,case_id,current_cache,*,output_case,new_policy,source_snapshot):
    """Copy an approved final exactly; current-run calls are explicitly zero.

    Historical request/ledger/report bytes live under ``approved_origin``. They
    are never promoted to current-run requests or counted as fresh calls. The
    controller may freeze its current ``run_request.json`` before this import.
    """
    origin=verify_approved_origin(prior_run,case_id,current_cache,source_snapshot=source_snapshot)
    source=Path(origin['origin_case_dir']);output=Path(output_case).resolve()
    _require(not output.is_relative_to(Path(prior_run).resolve()),'Never import approved content into its prior run.')
    _require(not (output/'seam_rescue').exists(),'An approved export cannot share a current seam-edit/review folder.')
    origin_copy=output/'approved_origin'
    manifest=read(source/'manifest.json')
    for name in ['manifest.json',*manifest['files']]:_copy_exact(source/name,origin_copy/name)
    for name in origin['preserved_final_files']:_copy_exact(source/name,output/name)
    old_report=read(source/'report.json');report=deepcopy(old_report)
    historical={key:value for key,value in old_report.items() if key.endswith(('_edits','_reviews','_lineage')) or key in {'new_full_page_generations','policy_schema'}}
    report.update(schema='riskscribe.adaptive_result.v2',policy_schema=new_policy['schema'],
        preserved_approved_export=True,approved_origin_run=str(Path(prior_run).resolve()),
        approved_origin_case_dir=str(source),approved_origin_completion_route=origin['origin_completion_route'],
        approved_origin_report_sha256=origin['origin_report_sha256'],historical_origin_call_accounting=historical,
        new_full_page_generations=0,new_masked_image_edits=0,reused_masked_image_edits=0,new_visual_reviews=0,
        new_image_calls=0,new_reviews=0,prior_masked_image_edits=old_report.get('total_masked_image_edits_across_lineage',old_report.get('new_masked_image_edits',0)),
        prior_visual_reviews=old_report.get('total_visual_reviews_across_lineage',old_report.get('new_visual_reviews',0)),
        preservation_revalidated_without_inference=True)
    receipt=dict(origin,approved_origin_dir=str(origin_copy),preserved_approved_export=True,
        new_policy_schema=new_policy['schema'],historical_origin_call_accounting=historical,
        copied_origin_files={name:sha(origin_copy/name) for name in ['manifest.json',*manifest['files']]})
    for name,value in (('approved_export_reuse.json',receipt),('report.json',report)):
        path=output/name
        if path.exists():_require(read(path)==value,'Approved import current receipt/report changed: '+name)
        else:write(path,value)
    eligible=[p for p in sorted(output.rglob('*')) if p.is_file() and p not in
              {output/name for name in ('manifest.json','result_bundle.zip','status.json','history.json','execution.log')}]
    files={p.relative_to(output).as_posix():dict(sha256=sha(p)) for p in eligible}
    bundle=output/'result_bundle.zip'
    if not bundle.exists():
        with zipfile.ZipFile(bundle,'w',zipfile.ZIP_DEFLATED) as archive:
            for path in eligible:archive.write(path,path.relative_to(output).as_posix())
    files['result_bundle.zip']=dict(sha256=sha(bundle))
    current_manifest=dict(schema='riskscribe.adaptive_exports.v2',status='completed',
        completion_route=origin['origin_completion_route'],preserved_approved_export=True,files=files)
    if (output/'manifest.json').exists():_require(read(output/'manifest.json')==current_manifest,'Approved import export manifest changed.')
    else:write(output/'manifest.json',current_manifest)
    write(output/'status.json',dict(status='completed',stage='preserved_approved_export',case_id=case_id,
        completion_route=origin['origin_completion_route'],final_exported=True,preserved_approved_export=True))
    return report
