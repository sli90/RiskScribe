"""Cached-page reflow followed only when needed by bounded seam-mask rescue."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import shutil
import sys
import zipfile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'generalized_template_fit'))
sys.path.insert(0,str(HERE.parent/'automatic_decoration'))
sys.path.insert(0,str(HERE))
from provenance import read,write,sha,digest,now,cached_case,immutable_copy,runtime_hashes
import adaptive_native as native
import validation
import native_ink
import stage2_native
from ocr_gate import inspect_artwork

POLICY=HERE/'policy.json'
FINAL_FILES=('final_infographic.png','final_infographic.svg','fit_plan.json','validation_report.json','browser_validation.json','independent_pixel_validation.json')

def passed(value):return value.get('passed') is True or value.get('status')=='passed'
def fresh_folder(base):
    if not base.exists():return base
    index=1
    while base.with_name(base.name+f'_execution_retry_{index:02d}').exists():index+=1
    return base.with_name(base.name+f'_execution_retry_{index:02d}')
def stage_hashes():
    names=('adaptive_native.py','adaptive_surface_detection.py','adaptive_surface_pockets.py')
    return {str(HERE/name):sha(HERE/name) for name in names}

def adopt_calibration(cache,calibration_root):
    if isinstance(calibration_root,(list,tuple)):
        calibration_root=next((path for path in calibration_root if (Path(path)/cache['case_id']/'SUMMARY.json').exists()),None)
        if calibration_root is None:return None
    root=Path(calibration_root);stamp=read(root/'CALIBRATION_INPUTS.json') if (root/'CALIBRATION_INPUTS.json').exists() else {}
    # The calibrator writes complete source/painting checks per case. Renderer
    # digests are independently bound here, avoiding any reuse after calibration.
    target=root/cache['case_id']/'SUMMARY.json'
    if not target.exists():return None
    if stamp.get('api_calls')!=0 or stamp.get('policy_canonical_sha256')!=digest(native._policy()):raise ValueError('Calibration policy/provenance differs.')
    for path in stamp.get('actual_stage1_module_files',[]):
        if str(Path(path)) not in stamp['files'] or sha(path)!=stamp['files'][str(Path(path))]:raise ValueError('Calibrated renderer changed.')
    if len(stamp.get('actual_stage1_module_files',[]))!=3:raise ValueError('Incomplete calibrated renderer fingerprint.')
    previous={Path(path).name:stamp['files'][str(Path(path))] for path in stamp['actual_stage1_module_files']}
    if {Path(path).name:value for path,value in stage_hashes().items()}!=previous:raise ValueError('Current renderer differs from the calibrated renderer.')
    result=read(target)
    for row in result['attempts']:
        if row.get('source_svg_sha256')!=cache['source_svg_sha256']:raise ValueError('Calibration source changed.')
        artwork=next(r for r in cache['artworks'] if r['attempt']==row['attempt'])
        if row['artwork_sha256']!=artwork['sha256'] or sha(row['artwork_path'])!=artwork['sha256']:raise ValueError('Calibration painting changed.')
    return result

def freeze_case(folder,cache,policy):
    request=dict(schema='riskscribe.adaptive_request.v2',source_svg_sha256=cache['source_svg_sha256'],input_sha256=cache['input_sha256'],
                 paintings=[r['sha256'] for r in cache['artworks']],policy_sha256=digest(policy),stage1_code=stage_hashes(),
                 full_page_generations=0,maximum_new_masked_image_edits=policy['stage2']['maximum_masked_edits_per_case'],
                 maximum_font_floor_relaxation=.15,canonical_content_locked=True)
    path=folder/'run_request.json'
    if path.exists() and read(path)!=request:raise ValueError('Adaptive case inputs changed; previous outputs preserved.')
    if not path.exists():write(path,request)
    write(folder/'generation_reuse.json',cache)
    immutable_copy(cache['input_path'],folder/'input.zip')

def export_case(folder,selected,artwork,cache,policy,route,history,extra):
    proof=read(Path(selected)/'independent_pixel_validation.json')
    if not proof.get('passed'):raise ValueError('Never export an unvalidated case.')
    if route not in {'stage1_native_pass','stage2_seam_rescue_pass'}:raise ValueError('Unknown adaptive completion route.')
    if proof.get('source_svg_sha256')!=cache['source_svg_sha256'] or proof.get('artwork_sha256')!=sha(artwork):raise ValueError('Validated content/artwork provenance differs.')
    if proof.get('final_svg_sha256')!=sha(Path(selected)/'final_infographic.svg') or proof.get('final_png_sha256')!=sha(Path(selected)/'final_infographic.png'):raise ValueError('Validated native export changed.')
    if not proof.get('complete_source_metadata_unchanged') or not proof.get('all_components_present_once') or proof.get('overlap_pairs') or proof.get('reading_order_violations'):raise ValueError('Native integrity/geometry is not a complete pass.')
    if not all(c.get('wording_display_strings_exact') and c.get('glyph_reference_sequence_and_path_shapes_exact') and c.get('informative_images_preserved') for c in proof.get('components',[])):raise ValueError('Native preservation proof is incomplete.')
    final=folder/'final'
    if final.exists():raise ValueError('A final output already exists; verify its manifest instead of overwriting it.')
    staging=folder/'final_staging';staging.mkdir()
    for name in FINAL_FILES:
        source=Path(selected)/name
        if not source.is_file():raise ValueError('Missing validated native artifact '+name)
        shutil.copyfile(source,staging/name)
    shutil.copyfile(artwork,staging/'artwork.png');staging.rename(final)
    report=dict(schema='riskscribe.adaptive_result.v2',status='completed',completion_route=route,
                stage1_native_pass=route=='stage1_native_pass',stage2_seam_rescue_pass=route=='stage2_seam_rescue_pass',
                source_svg_sha256=cache['source_svg_sha256'],source_input_sha256=cache['input_sha256'],
                canonical_records=proof.get('canonical_records'),canonical_wording_and_glyphs_preserved=True,
                native_chromium_geometry_and_independent_WCAG_passed=True,source_artwork_reused=True,
                new_full_page_generations=0,maximum_font_floor_relaxation=.15,policy_schema=policy['schema'],
                selected_fit=str(Path(selected).resolve()),artwork_sha256=sha(artwork),manual_per_case_edits=False,
                model_fallback_used=False,final_exported=True,**extra)
    write(folder/'report.json',report);write(folder/'history.json',history)
    eligible=[p for p in folder.rglob('*') if p.is_file() and p.name not in {'manifest.json','result_bundle.zip','execution.log','status.json','history.json'}
              and p.suffix.lower() in {'.json','.png','.svg','.txt'}]
    files={p.relative_to(folder).as_posix():dict(sha256=sha(p)) for p in eligible}
    with zipfile.ZipFile(folder/'result_bundle.zip','w',zipfile.ZIP_DEFLATED) as z:
        for p in eligible:z.write(p,p.relative_to(folder).as_posix())
    files['result_bundle.zip']=dict(sha256=sha(folder/'result_bundle.zip'))
    write(folder/'manifest.json',dict(schema='riskscribe.adaptive_exports.v2',status='completed',completion_route=route,files=files))
    return report

def process_case(source_run,output,case_id,*,calibration_root=None,seam_cache=None,rebuild_seams=False,reuse_rescued_run=None,native_diagnostics=None,preserve_approved_run=None,approved_source_snapshot=None,prior_model_run=None,prior_model_source_snapshot=None,source_preflight=None,phase='all',allow_paid=False,policy_path=POLICY):
    root=Path(output).resolve();cache=cached_case(source_run,case_id);folder=(root/'cases'/case_id).resolve()
    if not folder.is_relative_to((root/'cases').resolve()):raise ValueError('Case path leaves this adaptive run.')
    folder.mkdir(parents=True,exist_ok=True)
    policy=read(policy_path);history=read(folder/'history.json') if (folder/'history.json').exists() else []
    prior_model=None
    def event(stage,**data):
        value=dict(stage=stage,time=now(),**data);history.append(value);write(folder/'history.json',history)
        state=dict(status=stage,stage=stage,case_id=case_id,updated_at=now(),final_exported=False);state.update(data)
        write(folder/'status.json',state)
        print(json.dumps(dict(case_id=case_id,stage=stage)),flush=True)
    def finish_failed(reason,**details):
        report=dict(status='failed',completion_route=None,reason=reason,final_exported=False,canonical_content_dropped=False,
                    new_full_page_generations=0,manual_per_case_edits=False,**details)
        write(folder/'report.json',report);event('failed',reason=reason);return report
    def finish_stage2(selected_fit,artwork,original_artwork,extra):
        # Review the actual finished editorial page only after independent
        # native-content, Chromium geometry and pixel contrast verification.
        proof_path=Path(selected_fit)/'independent_pixel_validation.json'
        proof=read(proof_path)
        if not proof.get('passed'):raise ValueError('A final review requires passed native validation.')
        if not allow_paid:
            event('stage2_validated_review_pending',new_full_page_generations=0)
            return dict(status='stage2_validated_review_pending',final_exported=False)
        from visual_review import review_composite
        event('stage2_final_composite_review')
        review=review_composite(folder/'seam_rescue/visual_review',original_artwork,artwork,
            Path(selected_fit)/'final_infographic.png',proof_path,source_svg=cache['source_svg'],allow_paid=True)
        if not review.get('passed'):return finish_failed('Final native composite did not pass editorial review.',visual_review=review,**extra)
        report=export_case(folder,selected_fit,artwork,cache,policy,'stage2_seam_rescue_pass',history,
            dict(**extra,new_visual_reviews=1,final_composite_visual_review_passed=True,
                 visual_review_passed=True,review_target='validated_final_native_composite'))
        event('completed',completion_route=report['completion_route'],final_exported=True)
        return report
    # A completed export is immutable. A failed integrity check must not replace
    # its report or evidence with a new failure report during resume.
    if (folder/'manifest.json').exists():
        freeze_case(folder,cache,policy)
        manifest=read(folder/'manifest.json')
        if not all((folder/name).is_file() and sha(folder/name)==v['sha256'] for name,v in manifest['files'].items()):raise ValueError('Completed adaptive export changed.')
        return read(folder/'report.json')
    try:
        freeze_case(folder,cache,policy)
        if preserve_approved_run:
            if not approved_source_snapshot:raise ValueError('Approved preservation requires the frozen origin source snapshot.')
            from reused_rescue import import_approved_export
            event('preserving_approved_export')
            report=import_approved_export(preserve_approved_run,case_id,cache,output_case=folder,
                new_policy=policy,source_snapshot=approved_source_snapshot)
            event('completed',completion_route=report['completion_route'],final_exported=True,preserved_approved_export=True)
            return report
        if prior_model_run:
            if seam_cache or reuse_rescued_run:raise ValueError('History-only accounting cannot be mixed with rescued-artwork reuse.')
            if not prior_model_source_snapshot:raise ValueError('Historical model accounting requires its frozen source snapshot.')
            from model_history import import_model_history
            prior_model=import_model_history(prior_model_run,case_id,cache,output_case=folder,
                source_snapshot=prior_model_source_snapshot)
        stage1_path=folder/'stage1.json'
        if stage1_path.exists():calibration=read(stage1_path)
        else:
            event('stage1_cpu_calibration')
            calibration=adopt_calibration(cache,calibration_root) if calibration_root else None
            if calibration is None:
                from calibrate_stage1 import case_job
                calibration=case_job(source_run,root/'cpu_calibration',case_id,policy['stage1']['font_floor_relaxations'])
            write(stage1_path,calibration)
        candidates=[]
        for row in calibration['attempts']:
            original=next(a for a in cache['artworks'] if a['attempt']==row['attempt'])
            ocr_path=folder/f"cached_ocr_{row['attempt']:02d}.json"
            if not ocr_path.exists():write(ocr_path,inspect_artwork(original['path']))
            current_ocr=read(ocr_path)
            if row.get('stage1_native_pass') and current_ocr['status']=='passed':
                selected=Path(row['validated_candidate_folder'])
                if not read(selected/'independent_pixel_validation.json').get('passed'):raise ValueError('Adopted native validation is not a pass.')
                report=export_case(folder,selected,original['path'],cache,policy,'stage1_native_pass',history,
                                   dict(font_floor_relaxation=row['relaxation'],new_masked_image_edits=0,new_visual_reviews=0))
                event('completed',completion_route=report['completion_route'],final_exported=True);return report
            fit=Path(row['fit_dir'])
            unresolved=row.get('unresolved_components') or [r['component_id'] for r in row.get('native_fit',{}).get('failures',[])]
            if (fit/'candidate_geometry.json').exists() and not row.get('error'):
                candidates.append(dict(row=row,artwork=original,ocr=current_ocr,unresolved=unresolved,
                                       score=(len(unresolved),len(current_ocr['detections']),-row['relaxation'],row['attempt'])))
        event('stage1_needs_rescue',stage1_native_pass=False)
        if phase=='stage1':return dict(status='stage1_needs_rescue',completion_route=None,final_exported=False)
        if reuse_rescued_run:
            if not native_diagnostics:raise ValueError('A reused rescue requires independent native diagnostics.')
            from reused_rescue import import_artwork_and_fit
            event('stage2_import_validated_rescue')
            reused=import_artwork_and_fit(reuse_rescued_run,native_diagnostics,case_id,cache,output_case=folder,
                require_current_mask=policy['stage2'].get('reject_stale_failed_rescue_reuse',True))
            prior_reviews=reused['prior_visual_reviews']
            return finish_stage2(reused['fit_dir'],reused['artwork_path'],reused['preparation']['original_artwork_path'],
                dict(font_floor_relaxation=reused['font_floor_relaxation'],new_masked_image_edits=0,reused_masked_image_edits=1,
                     total_masked_image_edits_across_lineage=1,prior_visual_reviews=prior_reviews,
                     total_visual_reviews_across_lineage=prior_reviews+1,source_attempt=reused['rescue_plan']['source_attempt'],
                     unresolved_components=[row['component_id'] for row in reused['rescue_plan']['unresolved']],
                     native_fit_reused=True,seam_identity_proof=reused['composition']['identity_proof']))
        if not candidates:return finish_failed('No complete CPU diagnostic candidate is available for seam rescue.')
        from target_planner import plan_rescue,select_source_attempt
        override=policy['stage2'].get('authorized_source_overrides',{}).get(case_id,{})
        if override and not override.get('user_authorized'):raise ValueError('Source attempt override lacks user authorization.')
        selected,selection=select_source_attempt(cache['prepared_dir'],candidates,
            font_floor_relaxation=policy['stage2']['source_selection_font_floor_relaxation'],
            required_attempt=override.get('required_attempt'),allow_ocr_repair=override.get('allow_ocr_repair',False))
        write(folder/'source_attempt_selection.json',selection)
        if selected is None:return finish_failed('No eligible cached source at the required font floor.',source_selection=selection)
        # Source ranking is final BEFORE any joint planner can add repairs.
        # A difficult plan never causes a switch to a denser alternate painting.
        ocr_targets=[dict(component_id=f"artwork_ocr_{i:03d}",box=row['box'],text=row['text'])
            for i,row in enumerate(selected['ocr']['detections'])]
        plan=None
        if source_preflight:
            preflight=Path(source_preflight)/'cases'/case_id;receipt=preflight/'adoption_receipt.json'
            if receipt.is_file():
                adopted=read(receipt)
                if adopted.get('api_calls')!=0 or adopted.get('source_svg_sha256')!=cache['source_svg_sha256'] or adopted.get('input_sha256')!=cache['input_sha256'] or adopted.get('artwork_sha256')!=selected['artwork']['sha256']:
                    raise ValueError('CPU source-plan reuse provenance differs.')
                for path,value in adopted['module_and_policy_hashes'].items():
                    if sha(path)!=value:raise ValueError('CPU source-plan dependency changed.')
                for name,value in adopted['files'].items():
                    if sha(preflight/name)!=value:raise ValueError('CPU source-plan artifact changed.')
                if read(preflight/'source_attempt_selection.json')==selection:
                    plan=read(preflight/'rescue_plan.json')
                    if override.get('requested_targets_only') and {row['component_id'] for row in plan['unresolved']}!=set(selected['unresolved']):
                        raise ValueError('Requested-only plan contains an extra native repair.')
                    write(folder/'source_planning_reuse.json',dict(receipt_path=str(receipt.resolve()),receipt_sha256=sha(receipt),source_files=adopted['files'],api_calls=0))
        if plan is None:
            enriched=folder/'source_enriched_fit'
            signature=dict(source_svg_sha256=cache['source_svg_sha256'],artwork_sha256=selected['artwork']['sha256'],
                font_floor_relaxation=.15,adapter_sha256=sha(HERE/'stage2_native.py'),native_stage=stage_hashes())
            if (enriched/'source_enrichment_inputs.json').exists():
                if read(enriched/'source_enrichment_inputs.json')!=signature:raise ValueError('Source candidate enrichment inputs changed.')
            else:
                if enriched.exists():enriched=fresh_folder(enriched)
                event('stage2_source_candidate_enrichment',source_attempt=selected['artwork']['attempt'])
                from raster_cache import exact_raster_cache
                with exact_raster_cache(native.e) as raster_cache:
                    stage2_native.fit_artwork(selected['artwork']['path'],cache['prepared_dir'],enriched,.15,allow_relaxation=True)
                write(enriched/'source_enrichment_inputs.json',signature)
                write(enriched/'exact_raster_cache.json',raster_cache.stats())
            plan=plan_rescue(cache['prepared_dir'],enriched,selected['unresolved'],ocr_targets=ocr_targets,
                allow_additional_repairs=False,compact_targets=policy['stage2']['compact_targets'])
            write(folder/'requested_only_plan.json',plan)
            if plan['status']!='planned' and not override.get('requested_targets_only'):
                plan=plan_rescue(cache['prepared_dir'],enriched,selected['unresolved'],ocr_targets=ocr_targets,
                    allow_additional_repairs=True,compact_targets=policy['stage2']['compact_targets'])
        if plan['status']!='planned':return finish_failed('Selected source has no safe joint surgical plan.',target_plan=plan)
        plan['source_attempt']=selected['artwork']['attempt']
        plan['source_attempt_selection']=selection
        write(folder/'rescue_plan.json',plan)
        from seam_rescue import prepare_rescue,compose_rescue
        seam=folder/'seam_rescue';preparation_path=seam/'preparation_receipt.json'
        cached_edit=None
        if seam_cache:
            from cached_seam import reuse_cached_seam
            cached_edit=reuse_cached_seam(seam_cache,case_id,selected['artwork']['path'],plan,output=None if rebuild_seams else seam,
                require_current_mask=not rebuild_seams and policy['stage2'].get('reject_stale_failed_rescue_reuse',True))
            if rebuild_seams and cached_edit:
                saved=seam/'prior_seam_lineage.json'
                if saved.exists() and read(saved)!=cached_edit:raise ValueError('Prior seam lineage changed.')
                if not saved.exists():write(saved,cached_edit)
        event('stage2_preseeding',source_attempt=selected['artwork']['attempt'],unresolved_components=[r['component_id'] for r in plan['unresolved']])
        # prepare_rescue owns its exact preparation filename and resume guards.
        prep_saved=folder/'seam_preparation.json'
        if prep_saved.exists():preparation=read(prep_saved)
        elif cached_edit and not rebuild_seams:
            preparation=cached_edit['preparation'];write(prep_saved,preparation)
        else:
            preparation=prepare_rescue(selected['artwork']['path'],plan['unresolved'],plan['passing'],seam/'preparation',
                                       read(cache['art_direction_path']),ocr_targets=plan.get('ocr_targets',[]),
                                       bridge_gap_pixels=policy['stage2']['bridge_gap_pixels'])
            write(prep_saved,preparation)
        from masked_backend import build_seam_prompt,generate_masked_seam
        prompt=seam/'seam_prompt.txt';text=build_seam_prompt(read(cache['art_direction_path']))
        if prompt.exists() and prompt.read_text(encoding='utf-8')!=text:raise ValueError('Prepared seam prompt changed.')
        if not prompt.exists():prompt.write_text(text,encoding='utf-8')
        if not allow_paid:
            event('stage2_prepared_no_api',new_full_page_generations=0);return dict(status='stage2_prepared_no_api',final_exported=False)
        if prior_model:
            if prior_model['prior_masked_image_edits']+1>policy['stage2']['maximum_masked_edits_across_lineage']:
                raise ValueError('Historical masked-image budget does not permit another edit.')
            if prior_model['prior_visual_reviews']+1>policy['stage2']['maximum_visual_reviews_across_lineage']:
                raise ValueError('Historical visual-review budget does not permit another review.')
        event('stage2_masked_edit')
        source,_=native.load_source(cache['prepared_dir'])
        edited=cached_edit['edited'] if cached_edit and not rebuild_seams else generate_masked_seam(seam/'edit',preparation['seeded_artwork_path'],preparation['api_mask_path'],prompt,
                                    (source.width,source.height),allow_paid=True)
        composited_path=seam/'rescued_artwork.png';composite_receipt=seam/'composite_receipt.json'
        if composite_receipt.exists():composition=read(composite_receipt)
        else:
            composition=compose_rescue(selected['artwork']['path'],preparation['seeded_artwork_path'],edited['artwork_path'],
                                       preparation=preparation,out=composited_path)
            write(composite_receipt,composition)
        if sha(composition['output_path'])!=composition['output_sha256'] or composition['original_artwork_sha256']!=selected['artwork']['sha256']:raise ValueError('Rescued artwork receipt changed.')
        if not composition['identity_proof']['passed']:return finish_failed('Seam pixel ownership failed.')
        artwork=Path(composition['output_path']);ocr=inspect_artwork(artwork);write(seam/'rescued_ocr.json',ocr)
        if ocr['status']!='passed':return finish_failed('Rescued painting still contains possible text.',artwork_ocr=ocr)
        fitting_policy=native._policy()
        # Keep an eight-pixel material buffer between statistical edge windows
        # and editable paint. The protected core is larger than this fit target.
        fitting_policy['stage2_surface_overrides']={r['component_id']:r['box'] for r in plan['unresolved']}
        write(seam/'native_fitting_policy.json',fitting_policy)
        passed_fit=None;relaxation=None
        rescue_relaxations=[r for r in policy['stage1']['font_floor_relaxations'] if r>=selected['row']['relaxation']]
        for relax in rescue_relaxations:
            fit=folder/f'stage2_fit_{round(relax*100):02d}'
            event('stage2_native_reflow',font_floor_relaxation=relax)
            signature=dict(source=cache['source_svg_sha256'],artwork=sha(artwork),policy=digest(fitting_policy),relaxation=relax,renderer=stage_hashes(),stage2_adapter_sha256=sha(HERE/'stage2_native.py'))
            if (fit/'validation_report.json').exists():
                if read(fit/'fit_inputs.json')!=signature:raise ValueError('Saved Stage-2 native fit inputs changed.')
                fitted=read(fit/'validation_report.json')
            else:
                if fit.exists():fit=fresh_folder(fit)
                from raster_cache import exact_raster_cache
                with exact_raster_cache(native.e) as raster_cache:
                    fitted=stage2_native.fit_artwork(artwork,cache['prepared_dir'],fit,relax,policy=fitting_policy,allow_relaxation=bool(relax))
                write(fit/'exact_raster_cache.json',raster_cache.stats())
                write(fit/'fit_inputs.json',signature)
            if not passed(fitted):continue
            for index,target in enumerate((6.,9.,15.),1):
                synced=folder/f'stage2_fit_{round(relax*100):02d}_contrast_{index:02d}'
                if (synced/'independent_pixel_validation.json').exists():checked=read(synced/'independent_pixel_validation.json')
                else:
                    if synced.exists():synced=fresh_folder(synced)
                    sync=native_ink.synchronize_ink(cache['source_svg'],fit,synced,artwork,target_ratio=target,quantitative_target_ratio=target)
                    if not passed(sync):continue
                    checked=validation.validate_fit(synced,cache['source_svg'],artwork)
                if checked.get('passed'):passed_fit=synced;relaxation=relax;break
                # A quantitative pigment miss also gets the bounded stronger
                # ink retries; every result still needs the original validator.
            if passed_fit:break
        if not passed_fit:return finish_failed('Seam-rescued artwork did not pass native fitting and validation.')
        prior_images=prior_model['prior_masked_image_edits'] if prior_model else (1 if cached_edit else 0)
        prior_reviews=prior_model['prior_visual_reviews'] if prior_model else (cached_edit['prior_visual_reviews'] if cached_edit else 0)
        return finish_stage2(passed_fit,artwork,selected['artwork']['path'],
                           dict(font_floor_relaxation=relaxation,new_masked_image_edits=0 if cached_edit and not rebuild_seams else 1,
                                reused_masked_image_edits=1 if cached_edit and not rebuild_seams else 0,
                                prior_masked_image_edits=prior_images,
                                total_masked_image_edits_across_lineage=prior_images+1 if prior_model else (2 if cached_edit and rebuild_seams else 1),
                                prior_visual_reviews=prior_reviews,
                                total_visual_reviews_across_lineage=1+prior_reviews,
                                source_attempt=selected['artwork']['attempt'],unresolved_components=[r['component_id'] for r in plan['unresolved']],
                                seam_identity_proof=composition['identity_proof'],native_fit_reused=False,
                                rebuilt_seams=bool(rebuild_seams),bridge_count=len(preparation.get('bridges',[]))))
    except Exception as error:
        from masked_backend import _safe_error
        return finish_failed('Adaptive workflow error.',error_type=type(error).__name__,error=_safe_error(error))

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source-run',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--case',required=True);p.add_argument('--calibration',type=Path,action='append');p.add_argument('--phase',choices=('stage1','all'),default='all')
    p.add_argument('--reuse-rescued-run',type=Path,help='Re-review an unchanged rescued artwork and its validated native composite, without an image call.')
    p.add_argument('--native-diagnostics',type=Path,help='Independent proof directory for --reuse-rescued-run.')
    p.add_argument('--preserve-approved-run',type=Path,help='Import an already approved export byte-identically without model calls.')
    p.add_argument('--approved-source-snapshot',type=Path)
    p.add_argument('--prior-model-run',type=Path,help='Historical API accounting only; no rescued image or geometry reuse.')
    p.add_argument('--prior-model-source-snapshot',type=Path)
    p.add_argument('--source-preflight',type=Path,help='Optional hash-bound CPU-only source-planning results.')
    p.add_argument('--seam-cache',type=Path,help='Reuse a completed masked edit from a preserved earlier pilot; never submit it again.')
    p.add_argument('--rebuild-seams',action='store_true',help='Record a prior edit as history and generate one new gap-bridged seam edit instead of reusing its old mask.')
    p.add_argument('--allow-seam-edits',action='store_true');a=p.parse_args()
    result=process_case(a.source_run,a.output,a.case,calibration_root=a.calibration,seam_cache=a.seam_cache,rebuild_seams=a.rebuild_seams,
        reuse_rescued_run=a.reuse_rescued_run,native_diagnostics=a.native_diagnostics,preserve_approved_run=a.preserve_approved_run,
        approved_source_snapshot=a.approved_source_snapshot,prior_model_run=a.prior_model_run,
        prior_model_source_snapshot=a.prior_model_source_snapshot,source_preflight=a.source_preflight,phase=a.phase,allow_paid=a.allow_seam_edits)
    print(json.dumps(result,indent=2));return 0 if result['status'] in {'completed','stage1_needs_rescue','stage2_prepared_no_api','stage2_validated_review_pending'} else 2
if __name__=='__main__':raise SystemExit(main())
