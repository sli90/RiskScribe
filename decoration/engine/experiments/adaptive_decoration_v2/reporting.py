"""Honest adaptive stage counts, immutable-source audit and portable gallery."""
from collections import Counter
from html import escape
from pathlib import Path
import zipfile
import numpy as np
from PIL import Image,ImageOps,ImageDraw,ImageFont
from provenance import read,write,sha,digest,verify_parent,runtime_hashes,now

ROUTES={'stage1_native_pass','stage2_seam_rescue_pass'}

def _local_model_jobs(folder):
    """Count semantic jobs recorded in this case, excluding preserved origins.

    Started/failed jobs count as jobs too: a missing final export must not hide
    an attempted API operation. This is deliberately not an HTTP-call count.
    """
    folder=Path(folder);image_path=folder/'seam_rescue/edit/seam_edit_calls.json'
    images=read(image_path) if image_path.exists() else []
    review_path=folder/'seam_rescue/visual_review/visual_review_attempt.json'
    return dict(masked_image_edits=len(images),final_composite_reviews=int(review_path.exists()))

def summarize(root):
    root=Path(root);manifest=read(root/'batch_manifest.json');rows=[]
    for source in manifest['cases']:
        folder=root/'cases'/source['case_id'];p=folder/'status.json'
        status=read(p) if p.exists() else dict(status='queued')
        report=read(folder/'report.json') if (folder/'report.json').exists() else {}
        rows.append(dict(case_id=source['case_id'],status=status['status'],completion_route=report.get('completion_route'),
                         final_exported=bool(report.get('final_exported')),reason=report.get('reason'),
                         baseline_status=source['baseline_status'],
                         preserved_approved_export=report.get('preserved_approved_export') is True,
                         current_run_model_jobs=_local_model_jobs(folder)))
    counts=dict(Counter(r['status'] for r in rows));observed=Counter(r['completion_route'] for r in rows if r['status']=='completed')
    routes={name:observed[name] for name in sorted(ROUTES)}
    result=dict(schema='riskscribe.adaptive_batch_summary.v3',updated_at=now(),case_count=len(rows),status_counts=counts,
                completion_routes=routes,stage1_flips=[r['case_id'] for r in rows if r['completion_route']=='stage1_native_pass' and r['baseline_status']!='completed'],
                preserved_approved_exports=[r['case_id'] for r in rows if r['status']=='completed' and r['preserved_approved_export']],
                newly_approved_exports=[r['case_id'] for r in rows if r['status']=='completed' and not r['preserved_approved_export']],
                current_run_model_jobs={key:sum(r['current_run_model_jobs'][key] for r in rows)
                                        for key in ('masked_image_edits','final_composite_reviews')},
                model_job_count_scope='Recorded semantic jobs in current case folders, including failed jobs; preserved origins and transport retries are excluded.',
                full_page_regenerations=0,cases=rows)
    write(root/'batch_summary.json',result);return result

def gallery(root):
    root=Path(root);summary=summarize(root);assets=root/'gallery_assets';assets.mkdir(exist_ok=True)
    sheet=Image.new('RGB',(1480,110+530*((len(summary['cases'])+3)//4)),'#f4f1e9');draw=ImageDraw.Draw(sheet)
    try:font=ImageFont.truetype('C:/Windows/Fonts/segoeui.ttf',18);bold=ImageFont.truetype('C:/Windows/Fonts/segoeuib.ttf',22)
    except OSError:font=bold=ImageFont.load_default()
    draw.text((20,15),'RiskScribe | Adaptive decoration',font=bold,fill='#243e42')
    draw.text((20,51),str(summary['completion_routes']),font=font,fill='#243e42');cards=[]
    for index,row in enumerate(summary['cases']):
        identity=row['case_id'];folder=root/'cases'/identity;image=folder/'final/final_infographic.png'
        x=20+(index%4)*360;y=95+(index//4)*530
        draw.rounded_rectangle((x,y,x+345,y+515),radius=8,fill='#fffdf7',outline='#d5dcd4')
        draw.text((x+12,y+10),identity,font=bold,fill='#243e42')
        route=row['completion_route'] or row['status'];draw.text((x+12,y+43),route.replace('_',' '),font=font,fill='#315e54')
        links='';picture='<div class="placeholder">No validated final exported</div>'
        if row['status']=='completed' and image.exists():
            thumb=Image.open(image).convert('RGB');thumb.thumbnail((700,900));thumb.save(assets/(identity+'.png'))
            small=ImageOps.contain(thumb,(320,425));sheet.paste(small,(x+12+(320-small.width)//2,y+80))
            picture=f'<img loading="lazy" src="gallery_assets/{identity}.png" alt="{escape(identity)} validated infographic">'
            links=f'<a href="cases/{identity}/final/final_infographic.png">PNG</a> <a href="cases/{identity}/final/final_infographic.svg">SVG</a>'
        else:draw.text((x+14,y+110),'No validated final exported',font=font,fill='#83532c')
        if (folder/'report.json').exists():links+=f' <a href="cases/{identity}/report.json">Report</a>'
        origin_note='Preserved approved export; no new model jobs.' if row['preserved_approved_export'] else ''
        cards.append(f'<article><h2>{escape(identity)}</h2><b>{escape(route)}</b><p>{escape(origin_note)}</p><p>{escape(row["reason"] or "")}</p>{picture}<nav>{links}</nav></article>')
    sheet.save(root/'CONTACT_SHEET.png')
    page='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RiskScribe adaptive results</title><style>
    *{box-sizing:border-box}body{font:16px Segoe UI,Arial;background:#f4f1e9;color:#243e42;margin:0}main{max-width:1200px;margin:auto;padding:28px 18px}article{background:#fffdf7;border:1px solid #d5dcd4;border-radius:10px;padding:20px;margin:22px 0}img{display:block;max-width:100%;max-height:1100px;margin:18px auto}nav{display:flex;gap:18px;flex-wrap:wrap}a{color:#20676a}.placeholder{padding:70px 20px;background:#eeebe4;margin:15px 0}b,p{overflow-wrap:anywhere}h1{font-size:clamp(26px,5vw,42px)}</style><main><h1>Adaptive decoration results</h1>
    <p>Stage 1 reuses unchanged paintings. Stage 2 adds sampled paper only where unresolved, edits the seam ring, and restores protected pixels. Only validated native composites are shown.</p>'''
    page+=f'<p>{summary["case_count"]} cases · {escape(str(summary["completion_routes"]))}</p><nav><a href="CONTACT_SHEET.png">Contact sheet</a><a href="failure_breakdown.json">Failure breakdown</a><a href="final_audit.json">Audit</a><a href="adaptive_results.zip">Result archive</a></nav>'
    page+=f'<p>{len(summary["preserved_approved_exports"])} approved exports preserved; {len(summary["newly_approved_exports"])} newly approved. Current run: {summary["current_run_model_jobs"]["masked_image_edits"]} masked image jobs, {summary["current_run_model_jobs"]["final_composite_reviews"]} final-composite review jobs, 0 full-page regenerations.</p>'
    (root/'GALLERY.html').write_text(page+''.join(cards)+'</main></html>',encoding='utf-8')
    write(root/'failure_breakdown.json',dict(schema='riskscribe.adaptive_failures.v3',completion_routes=summary['completion_routes'],
          preserved_approved_exports=summary['preserved_approved_exports'],newly_approved_exports=summary['newly_approved_exports'],
          current_run_model_jobs=summary['current_run_model_jobs'],full_page_regenerations=0,
          cases=[dict(row,details=read(root/'cases'/row['case_id']/'report.json') if (root/'cases'/row['case_id']/'report.json').exists() else {}) for row in summary['cases']]))
    return summary

def _require(condition,message):
    if not condition:raise ValueError(message)

def _hash_matches(path,expected):
    return isinstance(expected,str) and Path(path).is_file() and sha(path)==expected

def _manifest_hashes(folder,manifest):
    files=manifest.get('files');_require(isinstance(files,dict) and bool(files),'Export manifest is missing its file hashes.')
    for name,row in files.items():
        path=(folder/name).resolve()
        _require(path.is_relative_to(folder.resolve()),'Export manifest path leaves the case.')
        _require(_hash_matches(path,row.get('sha256')),'Export artifact hash differs: '+name)
    required={'report.json','final/final_infographic.svg','final/final_infographic.png','final/artwork.png',
              'final/independent_pixel_validation.json','final/browser_validation.json','final/validation_report.json'}
    _require(required<=set(files),'Export manifest omits required native validation artifacts.')
    return True


def _audit_final_review(folder,prep,compose,source,independent):
    """A bare-background pass never approves a new native infographic export."""
    from visual_review import MODEL,FINAL_SYSTEM,FINAL_USER_TEXT,_extract_review
    review_dir=folder/'seam_rescue/visual_review'
    review=read(review_dir/'visual_review_receipt.json');request=read(review_dir/'visual_review_request.json')
    attempt=read(review_dir/'visual_review_attempt.json')
    response=review_dir/'visual_review_response.json';result_path=review_dir/'visual_review_result.json'
    _require(review.get('status')=='completed' and review.get('passed') is True and
             review.get('model_requested')==review.get('model_returned')==MODEL and
             review.get('maximum_semantic_review_calls')==1 and review.get('automatic_client_retries')==0 and
             review.get('paid_calls')==1,'Final-composite visual gate/model/budget is not a complete pass.')
    for record in (review,request):
        _require(record.get('review_kind')=='final_native_composite' and
                 record.get('review_target')=='validated_final_native_composite' and
                 record.get('contains_native_content') is True and record.get('native_content_provided') is True and
                 record.get('native_validation_completed_before_review') is True,
                 'A bare-background review cannot approve this final native composite.')
    _require(request.get('instructions')==FINAL_SYSTEM and request.get('user_text')==FINAL_USER_TEXT,
             'Final-composite review rubric differs from the guarded finished-editorial rubric.')
    _require(review.get('request_fingerprint')==digest(request) and
             _hash_matches(review_dir/'visual_review_request.json',review.get('request_sha256')) and
             _hash_matches(response,review.get('response_sha256')) and _hash_matches(result_path,review.get('result_sha256')),
             'Visual review provenance hashes differ.')
    strict=_extract_review(read(response),expected_instructions=FINAL_SYSTEM)
    _require(read(result_path)==strict and all(review.get(key)==value for key,value in strict.items()),
             'Final-composite review pass differs from the strict model response.')
    expected=[prep['original_artwork_sha256'],compose['output_sha256'],independent['final_png_sha256']]
    images=request.get('artwork_inputs',[])
    _require([row.get('sha256') for row in images]==expected and
             images[2].get('role')=='validated_final_native_composite_to_review' and
             all(_hash_matches(row['path'],row['sha256']) for row in images),
             'Visual review did not assess the exact validated native composite and its painting context.')
    native_proof=request.get('validated_native_proof',{})
    _require(native_proof.get('sha256')==sha(folder/'final/independent_pixel_validation.json') and
             _hash_matches(native_proof['path'],native_proof['sha256']) and
             native_proof.get('source_svg_sha256')==source['source_svg_sha256'] and
             native_proof.get('artwork_sha256')==compose['output_sha256'] and
             native_proof.get('final_svg_sha256')==independent['final_svg_sha256'] and
             native_proof.get('final_png_sha256')==independent['final_png_sha256'] and
             native_proof.get('source_bytes_verified_against_proof') is True,
             'Reviewed final composite is not bound to its prior independent native validation.')
    native_inputs=request.get('validated_native_inputs',[])
    _require(len(native_inputs)==4 and all(_hash_matches(row['path'],row['sha256']) for row in native_inputs),
             'A validated native review input changed.')
    _require(review.get('original_artwork_sha256')==expected[0] and review.get('rescued_artwork_sha256')==expected[1] and
             review.get('final_composite_sha256')==expected[2] and
             review.get('independent_proof_sha256')==native_proof['sha256'] and
             review.get('source_svg_sha256')==source['source_svg_sha256'] and
             review.get('final_svg_sha256')==independent['final_svg_sha256'] and
             review.get('source_bytes_verified_against_proof') is True,
             'Final-composite review receipt differs from the exported native source/PNG/SVG/proof.')
    _require(attempt.get('model_requested')==MODEL and attempt.get('request_fingerprint')==review['request_fingerprint'] and
             attempt.get('response_sha256')==review['response_sha256'],'Final review attempted-call provenance differs.')
    return review

def _audit_source_selection(folder,source,*,preparation=None):
    """Recompute the source choice from the cached CPU/OCR evidence.

    Ranking is evaluated before joint planning can add extra repair targets.
    A caller override is accepted only when recorded in the frozen run policy.
    """
    from target_planner import select_source_attempt
    folder=Path(folder);receipt=read(folder/'source_attempt_selection.json')
    policy=read(folder.parents[1]/'policy.json')
    overrides=policy.get('stage2',{}).get('authorized_source_overrides',{})
    override=overrides.get(source['case_id'],{})
    required_attempt=override.get('required_attempt')
    allow_ocr_repair=override.get('allow_ocr_repair') is True
    _require(not allow_ocr_repair or (override.get('user_authorized') is True and required_attempt is not None),
             'An OCR-bearing source attempt requires explicit frozen user authorization.')
    _require(receipt.get('font_floor_relaxation')==.15 and
             receipt.get('caller_required_attempt')==required_attempt and
             receipt.get('caller_authorized_ocr_repair')==allow_ocr_repair,
             'Source selection differs from the exact 0.15 floor or its authorized exception.')
    candidates=[];calibration=read(folder/'stage1.json')
    originals={int(row['attempt']):row for row in source['artworks']}
    for row in calibration['attempts']:
        artwork=originals[int(row['attempt'])]
        _require(row.get('source_svg_sha256')==source['source_svg_sha256'] and
                 row.get('artwork_sha256')==artwork['sha256'] and
                 _hash_matches(artwork['path'],artwork['sha256']),
                 'Source-selection CPU diagnostics refer to different canonical input or painting.')
        ocr=read(folder/f"cached_ocr_{int(row['attempt']):02d}.json")
        _require(ocr.get('artwork_sha256')==artwork['sha256'],'Source-selection OCR refers to another cached painting.')
        unresolved=row.get('unresolved_components') or [failure['component_id'] for failure in row.get('native_fit',{}).get('failures',[])]
        if (Path(row['fit_dir'])/'candidate_geometry.json').exists() and not row.get('error'):
            candidates.append(dict(row=row,artwork=artwork,ocr=ocr,unresolved=unresolved))
    selected,recomputed=select_source_attempt(source['prepared_dir'],candidates,font_floor_relaxation=.15,
        required_attempt=required_attempt,allow_ocr_repair=allow_ocr_repair)
    _require(receipt==recomputed,'Source attempt selection differs from recomputed raw-count/area ranking.')
    if selected is None:
        _require(preparation is None,'A rejected source selection cannot produce a seam edit.')
    elif preparation is not None:
        _require(preparation.get('original_artwork_sha256')==receipt['selected_artwork_sha256'],
                 'The seam edit does not use the minimum-ranked cached source painting.')
        plan=read(folder/'rescue_plan.json')
        _require(plan.get('source_attempt')==receipt['selected_attempt'],
                 'The surgical plan switched source attempts after source selection.')
    return dict(source_attempt_selection_recomputed=True,selected_source_attempt=receipt.get('selected_attempt'),
                source_selection_font_floor=.15,selected_source_ocr_clean=receipt.get('selected_ocr_clean'),
                authorized_source_ocr_repair=allow_ocr_repair,
                selected_raw_unresolved_components=receipt.get('selected_raw_unresolved_components'))


def _audit_prior_model_history(folder,source):
    """Verify earlier semantic calls without granting any artwork reuse."""
    from model_history import verify_model_history
    receipt=read(Path(folder)/'prior_model_history.json')
    _require(verify_model_history(receipt,source) is True,'Historical model-call accounting did not verify.')
    _require(receipt.get('history_only') is True and receipt.get('rescued_artwork_reused') is False and
             receipt.get('geometry_reuse_authorized') is False and receipt.get('api_calls')==0,
             'Historical model-call evidence cannot authorize rescued-artwork or geometry reuse.')
    images=receipt.get('image_request_fingerprints',[]);reviews=receipt.get('review_request_fingerprints',[])
    _require(len(images)==len(set(images))==receipt.get('prior_masked_image_edits') and
             len(reviews)==len(set(reviews))==receipt.get('prior_visual_reviews'),
             'Historical model-call totals differ from their unique recorded semantic requests.')
    return dict(prior_model_history_verified=True,prior_masked_image_edits=len(images),prior_visual_reviews=len(reviews),
                image_request_fingerprints=images,review_request_fingerprints=reviews)


def _audit_stage2(folder,source,report,independent,*,require_selection=False):
    """Independently recompute ownership and the full masked-edit/review chain."""
    prep=read(folder/'seam_preparation.json');compose=read(folder/'seam_rescue/composite_receipt.json')
    selection=_audit_source_selection(folder,source,preparation=prep) if require_selection else {}
    if require_selection:
        from cached_seam import require_current_rescue_mask
        require_current_rescue_mask(prep,compose)
        _require(report.get('source_attempt')==selection.get('selected_source_attempt'),
                 'The completed report differs from its audited source-attempt selection.')
        _require(not (folder/'reused_rescue.json').exists() and not (folder/'seam_rescue/cached_seam_reuse.json').exists(),
                 'A fresh rescue cannot import failed rescued artwork or a stale masked edit.')
    _require(prep.get('status')=='prepared' and compose.get('status')=='composed_artwork_only','Incomplete seam preparation/composition.')
    hashes=prep.get('artifact_sha256',{})
    required={'seeded_artwork_path','edit_mask_path','api_mask_path','seed_mask_path','core_mask_path','passing_mask_path','allowed_union_path'}
    _require(required<=set(hashes),'Preparation omits protected-mask hashes.')
    for key,value in hashes.items():
        _require(key in prep and _hash_matches(prep[key],value),'Preparation artifact hash differs: '+key)
    originals={r['sha256'] for r in source['artworks']}
    _require(prep.get('original_artwork_sha256') in originals,'Seam source is not one of the frozen cached paintings.')
    _require(_hash_matches(prep['original_artwork_path'],prep['original_artwork_sha256']),'Original seam painting hash differs.')
    _require(compose.get('original_artwork_sha256')==prep['original_artwork_sha256'] and
             _hash_matches(compose['original_artwork_path'],prep['original_artwork_sha256']),'Composition original differs from preparation.')
    _require(compose.get('seeded_artwork_sha256')==hashes['seeded_artwork_path'] and
             _hash_matches(compose['seeded_artwork_path'],hashes['seeded_artwork_path']),'Composition seed differs from preparation.')
    _require(_hash_matches(compose['output_path'],compose.get('output_sha256')) and
             compose['output_sha256']==independent.get('artwork_sha256')==sha(folder/'final/artwork.png'),'Validated/exported artwork differs from seam output.')
    original=np.array(Image.open(prep['original_artwork_path']).convert('RGB'))
    result=np.array(Image.open(compose['output_path']).convert('RGB'))
    seed=np.array(Image.open(prep['seeded_artwork_path']).convert('RGB'))
    allowed=np.array(Image.open(prep['allowed_union_path']).convert('L'))>0
    passing=np.array(Image.open(prep['passing_mask_path']).convert('L'))>0
    core=np.array(Image.open(prep['core_mask_path']).convert('L'))>0
    seed_mask=np.array(Image.open(prep['seed_mask_path']).convert('L'))>0
    edit_mask=np.array(Image.open(prep['edit_mask_path']).convert('L'))
    api_mask=np.array(Image.open(prep['api_mask_path']).convert('RGBA'))
    shape=original.shape
    _require(result.shape==seed.shape==shape and all(mask.shape==shape[:2] for mask in (allowed,passing,core,seed_mask,edit_mask))
             and api_mask.shape==(*shape[:2],4),'Seam images/masks do not share the full-resolution canvas.')
    identity=bool(np.array_equal(result[~allowed],original[~allowed]) and
                  np.array_equal(result[passing],original[passing]) and np.array_equal(result[core],seed[core]))
    mask_ok=bool(not edit_mask[core].any() and not edit_mask[passing].any() and not seed_mask[passing].any()
                 and not allowed[passing].any() and np.array_equal(allowed,seed_mask|(edit_mask>0))
                 and np.array_equal(api_mask[...,3],255-edit_mask))
    _require(identity and compose.get('identity_proof',{}).get('passed') is True,'Recomputed seam pixel ownership failed.')
    _require(mask_ok,'API mask/protected core/passing ownership differs.')
    if 'bridge_mask_path' in prep:
        bridge=np.array(Image.open(prep['bridge_mask_path']).convert('L'))>0
        internal=np.array(Image.open(prep['internal_seam_mask_path']).convert('L'))>0
        paper=np.array(Image.open(prep['paper_union_mask_path']).convert('L'))>0
        _require(bridge.shape==internal.shape==paper.shape==edit_mask.shape and
                 not bridge[passing].any() and not bridge[~seed_mask].any() and not bridge[~allowed].any() and
                 not edit_mask[internal].any() and not seed_mask[~paper].any(),
                 'Bridged paper geometry edits a protected card or retains an internal diffusion seam.')
        if 'original_repair_footprint_path' in prep:
            footprint=np.array(Image.open(prep['original_repair_footprint_path']).convert('L'))>0
            _require(footprint.shape==edit_mask.shape and not edit_mask[~footprint].any() and not bridge[~footprint].any(),
                     'Paper bridging expands the edit beyond the original unresolved-target repair footprint.')
    alpha_path=compose.get('effective_composite_alpha_path')
    _require(alpha_path and _hash_matches(alpha_path,compose.get('effective_composite_alpha_sha256')),
             'Effective seam blend alpha is missing or changed.')
    effective=np.array(Image.open(alpha_path).convert('L'))
    _require(effective.shape==edit_mask.shape and not (effective>edit_mask).any() and
             not effective[core|passing|~allowed].any(),'Effective blend exceeds its immutable edit permission.')
    candidate=np.array(Image.open(compose['model_candidate_path']).convert('RGB'))
    base=original.copy();base[seed_mask]=seed[seed_mask]
    alpha=effective.astype(np.float32)[...,None]/255.
    replay=np.rint(base.astype(np.float32)*(1-alpha)+candidate.astype(np.float32)*alpha).astype(np.uint8)
    replay[core]=seed[core];replay[passing]=original[passing];replay[~allowed]=original[~allowed]
    _require(np.array_equal(replay,result),'Exact recorded seam composition cannot be replayed.')
    ledger=read(folder/'seam_rescue/edit/seam_edit_calls.json')
    edit_request_path=folder/'seam_rescue/edit/seam_edit_request_attempt_01.json';edit_request=read(edit_request_path)
    _require(isinstance(ledger,list) and len(ledger)==1,'Exactly one semantic masked edit must be recorded.')
    edit=ledger[0]
    _require(edit.get('status')=='completed' and edit.get('semantic_attempt')==1 and edit.get('model_requested')=='gpt-image-2'
             and edit.get('full_page_regeneration') is False and edit.get('mask_supplied') is True
             and edit.get('maximum_semantic_image_jobs')==1,'Masked edit model/budget/status differs.')
    _require(edit.get('request_fingerprint')==digest(edit_request) and
             all(edit.get(key)==value for key,value in edit_request.items()),'Masked edit ledger does not match its immutable request.')
    for path_key,hash_key in (('official_cli_path','official_cli_sha256'),('seeded_image_path','seeded_image_sha256'),
                              ('api_mask_path','api_mask_sha256'),('prompt_path','prompt_sha256'),
                              ('raw_artwork_path','raw_artwork_sha256'),('artwork_path','artwork_sha256')):
        _require(_hash_matches(edit[path_key],edit.get(hash_key)),'Masked edit input/output hash differs: '+path_key)
    _require(edit['seeded_image_sha256']==hashes['seeded_artwork_path'] and edit['api_mask_sha256']==hashes['api_mask_path'],
             'Masked edit did not use the audited seed/mask.')
    _require(edit['artwork_sha256']==compose.get('model_candidate_sha256') and
             _hash_matches(compose['model_candidate_path'],edit['artwork_sha256']),'Seam compositor candidate differs from the model receipt.')
    _require(edit.get('native_canvas')==[shape[1],shape[0]],'Masked edit native canvas differs.')
    review=_audit_final_review(folder,prep,compose,source,independent)
    ocr=read(folder/'seam_rescue/rescued_ocr.json')
    _require(ocr.get('status')=='passed' and not ocr.get('detections') and ocr.get('artwork_sha256')==compose['output_sha256'],
             'Rescued artwork OCR is not a matching pass.')
    request=read(folder/'run_request.json')
    _require(report['font_floor_relaxation']<=request['maximum_font_floor_relaxation']<=.15,'Font floor relaxation exceeds policy.')
    reuse_path=folder/'seam_rescue/cached_seam_reuse.json';prior_path=folder/'seam_rescue/prior_seam_lineage.json'
    history_path=folder/'prior_model_history.json'
    _require(not (reuse_path.exists() and prior_path.exists()),'A new case cannot both reuse and rebuild the same prior seam.')
    _require(not (history_path.exists() and (reuse_path.exists() or prior_path.exists())),
             'History-only accounting cannot be combined with artwork-reuse lineage.')
    if require_selection:_require(history_path.is_file(),'A fresh rescue omits its prior model-call history accounting.')
    historical=_audit_prior_model_history(folder,source) if history_path.exists() else {}
    prior=historical.get('prior_visual_reviews',0);prior_fingerprints=set(historical.get('image_request_fingerprints',[]))
    for path in (reuse_path,prior_path):
        if not path.exists():continue
        reuse=read(path)['provenance'];prior=reuse['prior_visual_review_calls']
        _require(reuse.get('plan_ownership_geometry_equal') is True and reuse.get('api_calls')==0 and
                 reuse.get('original_artwork_sha256')==prep['original_artwork_sha256'] and
                 reuse.get('source_svg_sha256')==source['source_svg_sha256'],
                 'Preserved masked edit lineage differs from the selected content or geometry.')
        _require(bool(reuse.get('source_files')) and all(_hash_matches(name,value) for name,value in reuse['source_files'].items()),
                 'A preserved paid-edit lineage artifact changed.')
        prior_fingerprints.add(reuse['original_request_fingerprint'])
    local={edit['request_fingerprint']};total=len(local|prior_fingerprints)
    new=len(local-prior_fingerprints);reused=int(bool(local&prior_fingerprints))
    if reuse_path.exists():_require(reused==1,'Imported rescue does not use the original paid edit identity.')
    if prior_path.exists():_require(new==1 and total==2,'Gap-bridge rebuild must add exactly one new seam edit to its preserved prior edit.')
    if history_path.exists():_require(new==1 and reused==0,'A history-only fresh rescue reused an earlier semantic image job.')
    policy=read(folder.parents[1]/'policy.json')['stage2']
    _require(report.get('new_masked_image_edits')==new and report.get('reused_masked_image_edits')==reused and
             report.get('prior_masked_image_edits',len(prior_fingerprints))==len(prior_fingerprints) and
             report.get('total_masked_image_edits_across_lineage')==total and
             total<=policy.get('maximum_masked_edits_across_lineage',1) and
             report.get('new_visual_reviews')==1 and report.get('prior_visual_reviews')==prior and
             report.get('total_visual_reviews_across_lineage')==prior+1 and
             prior+1<=policy.get('maximum_visual_reviews_across_lineage',prior+1),
             'Image/review totals exceed or misrepresent the preserved lineage.')
    if (folder/'reused_rescue.json').exists():
        imported=read(folder/'reused_rescue.json');origin=imported['provenance']
        _require(origin.get('final_composite_review_still_required') is True and origin.get('api_calls')==0 and
                 origin.get('source_svg_sha256')==source['source_svg_sha256'] and origin.get('artwork_sha256')==compose['output_sha256'] and
                 all(_hash_matches(path,value) for path,value in origin['source_files'].items()),
                 'Reused rescued artwork/native-fit import evidence changed.')
    return dict(**selection,prior_model_history_verified=bool(historical),
                pixel_identity_recomputed=identity,mask_protection_recomputed=mask_ok,
                exact_seam_blend_replayed=True,model_edit_receipt_chain_passed=True,visual_review_receipt_chain_passed=True,
                final_native_composite_review_passed=True,artwork_ocr_passed=True,
                total_masked_image_edits_across_lineage=total,total_visual_reviews_across_lineage=prior+1)

def _audit_preserved_approval(folder,source,report,independent):
    """Bind an exact approved export to its historical validators and review."""
    from reused_rescue import verify_approved_origin
    receipt=read(folder/'approved_export_reuse.json')
    origin=verify_approved_origin(receipt['origin_run'],source['case_id'],source,
                                 source_snapshot=receipt['source_snapshot'])
    _require(all(receipt.get(key)==value for key,value in origin.items()),
             'Preserved approved-origin verification differs from its immutable source evidence.')
    _require(receipt.get('preserved_approved_export') is True and report.get('preserved_approved_export') is True and
             receipt.get('origin_completion_route')==report.get('completion_route') and
             report.get('approved_origin_run')==receipt['origin_run'] and
             report.get('approved_origin_report_sha256')==receipt['origin_report_sha256'],
             'Preserved approval source, route or report identity differs.')
    for record in (receipt,report):
        _require(record.get('new_image_calls')==0 and record.get('new_reviews')==0,
                 'A preserved approved export cannot claim new model calls.')
    _require(report.get('new_masked_image_edits')==report.get('new_visual_reviews')==report.get('new_full_page_generations')==0 and
             not (folder/'seam_rescue').exists() and _local_model_jobs(folder)==dict(masked_image_edits=0,final_composite_reviews=0),
             'A preserved approved export contains current-run seam or review work.')
    copied=(folder/'approved_origin').resolve()
    _require(receipt.get('approved_origin_dir')==str(copied),'Copied approved-origin evidence location differs.')
    original_manifest=read(receipt['origin_manifest_path'])
    expected={'manifest.json':receipt['origin_manifest_sha256'],
              **{name:row['sha256'] for name,row in original_manifest['files'].items()}}
    _require(receipt.get('copied_origin_files')==expected and
             all(_hash_matches(copied/name,value) for name,value in expected.items()),
             'Copied historical approval/native evidence differs from its original bytes.')
    final_files=receipt['preserved_final_files']
    _require(all(_hash_matches(folder/name,value) for name,value in final_files.items()) and
             independent['final_png_sha256']==final_files['final/final_infographic.png'] and
             independent['final_svg_sha256']==final_files['final/final_infographic.svg'],
             'A preserved final differs from its already approved native PNG/SVG/proof.')
    proof=dict(preserved_approved_export=True,approved_origin_verified=True,origin_runtime_snapshot_verified=True,
               exact_approved_export_bytes_preserved=True,new_masked_image_edits=0,new_visual_reviews=0,
               origin_run=receipt['origin_run'],historical_completion_route=receipt['origin_completion_route'])
    if origin.get('stage2_validation'):proof.update(origin['stage2_validation'])
    return proof


def audit(root):
    root=Path(root);summary=summarize(root);issues=[];cases=[]
    try:parent=verify_parent(read(root/'run03_preservation_snapshot.json'))
    except Exception as error:parent=dict(passed=False,error=str(error))
    if not parent['passed']:issues.append('Frozen run03 artifacts or audited code changed or their snapshot is missing.')
    freeze_path=root/'adaptive_runtime_freeze.json'
    runtime=read(freeze_path) if freeze_path.exists() else {'files':{}}
    current=runtime_hashes();frozen=runtime.get('files',{})
    changed_runtime=sorted(p for p in set(current)|set(frozen) if current.get(p)!=frozen.get(p))
    if not freeze_path.exists() or not frozen or changed_runtime:issues.append('Adaptive runtime freeze is missing, incomplete or differs from the current runtime.')
    policy_path=Path(__file__).resolve().parent/'policy.json'
    if not _hash_matches(root/'policy.json',sha(policy_path)):issues.append('Run policy differs from the frozen adaptive policy.')
    sources={row['case_id']:row for row in read(root/'batch_manifest.json')['cases']}
    for row in summary['cases']:
        folder=root/'cases'/row['case_id'];proof=dict(case_id=row['case_id'],status=row['status'],completion_route=row['completion_route'])
        try:
            if row['status']=='completed':
                source=sources[row['case_id']];report=read(folder/'report.json');manifest=read(folder/'manifest.json')
                independent=read(folder/'final/independent_pixel_validation.json')
                hashes=_manifest_hashes(folder,manifest)
                _require(report.get('status')=='completed' and report.get('final_exported') is True and
                         row['completion_route'] in ROUTES and manifest.get('completion_route')==row['completion_route'],
                         'Completed export route/status differs.')
                _require(independent.get('passed') is True and report.get('new_full_page_generations')==0,'Native validation is not a complete pass.')
                _require(independent.get('final_svg_sha256')==sha(folder/'final/final_infographic.svg') and
                         independent.get('final_png_sha256')==sha(folder/'final/final_infographic.png'),'Validated native export hashes differ.')
                _require(independent.get('source_svg_sha256')==source['source_svg_sha256'] and
                         _hash_matches(source['source_svg'],source['source_svg_sha256']) and
                         _hash_matches(source['input_path'],source['input_sha256']),'Canonical source/input provenance differs.')
                _require(independent.get('artwork_sha256')==report.get('artwork_sha256')==sha(folder/'final/artwork.png'),
                         'Validated artwork/export provenance differs.')
                _require(independent.get('complete_source_metadata_unchanged') is True and
                         independent.get('all_components_present_once') is True and
                         not independent.get('overlap_pairs') and not independent.get('reading_order_violations'),
                         'Native component metadata, collision or reading-order checks failed.')
                _require(bool(independent.get('components')) and all(c.get('wording_display_strings_exact') and
                         c.get('glyph_reference_sequence_and_path_shapes_exact') and c.get('informative_images_preserved')
                         for c in independent['components']),'Native wording/glyph/image preservation proof is incomplete.')
                _require(read(folder/'final/browser_validation.json').get('passed') is True,'Chromium geometry validation is not a pass.')
                if report.get('preserved_approved_export') is True:
                    proof.update(_audit_preserved_approval(folder,source,report,independent))
                elif row['completion_route']=='stage2_seam_rescue_pass':proof.update(_audit_stage2(folder,source,report,independent,require_selection=True))
                else:_require(independent['artwork_sha256'] in {r['sha256'] for r in source['artworks']},'Stage-1 output did not use an unchanged cached painting.')
                proof.update(passed=True,export_hashes_passed=hashes,canonical_records=independent['canonical_records'])
            elif row['status']=='failed':
                okay=not (folder/'final').exists() and not (folder/'manifest.json').exists();proof['no_unvalidated_export']=okay
                _require(okay,'Failed case has a published final.')
                if (folder/'prior_model_history.json').exists():proof.update(_audit_prior_model_history(folder,sources[row['case_id']]))
                elif _local_model_jobs(folder)['masked_image_edits']:
                    _require(False,'A fresh failed masked edit omits its prior model-call history accounting.')
                if (folder/'source_attempt_selection.json').exists():
                    prep=read(folder/'seam_preparation.json') if (folder/'seam_preparation.json').exists() else None
                    proof.update(_audit_source_selection(folder,sources[row['case_id']],preparation=prep))
                elif _local_model_jobs(folder)['masked_image_edits']:
                    _require(False,'A fresh failed masked edit omits its source-selection audit receipt.')
            else:
                _require(not (folder/'final').exists() and not (folder/'manifest.json').exists(),'Pending case has a published final.')
                proof['pending']=True
        except Exception as error:
            proof.update(passed=False,audit_error=str(error));issues.append(row['case_id']+': '+str(error))
        cases.append(proof)
    result=dict(schema='riskscribe.adaptive_audit.v3',status='passed' if not issues else 'failed',audit_issues=issues,
                run03_preservation=parent,adaptive_runtime_changed=changed_runtime,case_count=len(cases),completion_routes=summary['completion_routes'],
                stage1_flips=summary['stage1_flips'],full_page_regenerations=0,cases=cases,
                preserved_approved_exports=summary['preserved_approved_exports'],newly_approved_exports=summary['newly_approved_exports'],
                current_run_model_jobs=summary['current_run_model_jobs'],
                all_cases_completed=bool(cases) and all(row['status']=='completed' for row in cases),
                count_completed=sum(row['status']=='completed' for row in cases),
                count_failed=sum(row['status']=='failed' for row in cases),
                count_pending=sum(row['status'] not in {'completed','failed'} for row in cases),
                status_scope='Integrity of current artifacts; completion counts are reported separately.')
    write(root/'final_audit.json',result);return result

def package(root):
    root=Path(root);paths=[root/n for n in ('GALLERY.html','CONTACT_SHEET.png','failure_breakdown.json','final_audit.json','batch_summary.json','batch_manifest.json','policy.json','adaptive_runtime_freeze.json','run03_preservation_snapshot.json')]
    paths+=list((root/'gallery_assets').glob('*.png'))
    for folder in (root/'cases').iterdir():
        for name in ('manifest.json','report.json','status.json','generation_reuse.json','rescue_plan.json','seam_preparation.json',
                     'source_attempt_selection.json','approved_export_reuse.json','prior_model_history.json','run_request.json','stage1.json',
                     'cached_ocr_01.json','cached_ocr_02.json'):
            if (folder/name).is_file():paths.append(folder/name)
        if (folder/'final').exists():paths+=list((folder/'final').glob('*'))
        for path in (folder/'seam_rescue').rglob('*.json') if (folder/'seam_rescue').exists() else []:paths.append(path)
        for path in (folder/'approved_origin').rglob('*.json') if (folder/'approved_origin').exists() else []:paths.append(path)
        for name in ('seam_rescue/seam_prompt.txt','seam_rescue/preparation/seam_debug_guide.png','seam_rescue/preparation/edit_mask.png'):
            if (folder/name).is_file():paths.append(folder/name)
    with zipfile.ZipFile(root/'adaptive_results.zip','w',zipfile.ZIP_DEFLATED) as z:
        for path in sorted(set(p for p in paths if p.is_file())):z.write(path,path.relative_to(root).as_posix())
    with zipfile.ZipFile(root/'adaptive_results.zip') as z:
        if z.testzip() is not None:raise ValueError('Adaptive archive CRC failed.')
    return str(root/'adaptive_results.zip')
