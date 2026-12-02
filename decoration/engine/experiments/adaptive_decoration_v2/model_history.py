"""Hash-bound model-call accounting without geometry or rescued-artwork reuse."""
from __future__ import annotations

from pathlib import Path

from provenance import read,write,sha,digest,verify_origin_runtime


def _require(value,message):
    if not value:raise ValueError(message)


def collect_prior_model_history(prior_run,case_id,current_cache,*,source_snapshot):
    """Count unique prior semantic requests across linked case revisions.

    Only canonical content identity must match. Changed source attempts, repair
    targets and masks do not invalidate accounting, and do not authorize their
    pixels to be reused. Copied ledgers are deduplicated by request fingerprint.
    """
    prior_run=Path(prior_run).resolve()
    _require(isinstance(case_id,str) and Path(case_id).name==case_id and case_id not in ('.','..'),'Invalid model-history case identity.')
    _require(current_cache.get('case_id',case_id)==case_id,'Model history case differs from current canonical source.')
    files={};images={};reviews={};roots=set();pending=[prior_run]

    def artifact(path,expected=None):
        path=Path(path).resolve()
        _require(path.is_file(),'Missing prior model-call evidence: '+str(path))
        actual=sha(path)
        _require(expected is None or actual==expected,'Prior model-call evidence changed: '+str(path))
        files[str(path)]=actual
        return path

    def record(path,expected=None):return read(artifact(path,expected))

    def lineage(value):
        if isinstance(value,list):
            for item in value:lineage(item)
        elif isinstance(value,dict):
            for key,item in value.items():
                if key in {'source_run','prior_run'} and isinstance(item,str):pending.append(Path(item).resolve())
                elif key=='source_lineage' and isinstance(item,list):
                    pending.extend(Path(path).resolve() for path in item)
                elif key=='source_files' and isinstance(item,dict):
                    for path,expected in item.items():artifact(path,expected)
                elif isinstance(item,(dict,list)):lineage(item)

    while pending:
        root=pending.pop()
        if root in roots:continue
        _require(len(roots)<16,'Model-call history is cyclic or excessively deep.')
        roots.add(root);folder=(root/'cases'/case_id).resolve()
        _require(folder.is_relative_to(root/'cases'),'Model-call history case path leaves its source run.')
        request=record(folder/'run_request.json')
        _require(request.get('source_svg_sha256')==current_cache['source_svg_sha256'] and
                 request.get('input_sha256')==current_cache['input_sha256'],
                 'Prior model history belongs to different canonical source content.')
        if (folder/'report.json').is_file():record(folder/'report.json')
        for name in ('seam_rescue/cached_seam_reuse.json','seam_rescue/prior_seam_lineage.json','reused_rescue.json'):
            path=folder/name
            if path.is_file():lineage(record(path))

        edit=folder/'seam_rescue/edit';ledger_path=edit/'seam_edit_calls.json'
        if ledger_path.exists():
            ledger=record(ledger_path)
            _require(isinstance(ledger,list) and len(ledger)==1,'Prior masked-image ledger must identify exactly one semantic request.')
            row=ledger[0];request_path=edit/'seam_edit_request_attempt_01.json';job=record(request_path)
            fingerprint=digest(job)
            _require(row.get('request_fingerprint')==fingerprint and all(row.get(key)==value for key,value in job.items()),
                     'Prior masked-image request fingerprint differs from its ledger.')
            _require(row.get('model_requested')=='gpt-image-2' and row.get('mask_supplied') is True and
                     row.get('full_page_regeneration') is False and row.get('semantic_attempt')==1 and
                     row.get('maximum_semantic_image_jobs')==1,'Prior image history is not one bounded masked edit.')
            _require(row.get('status') in {'started','failed','completed'},'Unknown prior image-call state.')
            if row.get('status')=='completed':
                for path_key,hash_key in (('official_cli_path','official_cli_sha256'),('seeded_image_path','seeded_image_sha256'),
                        ('api_mask_path','api_mask_sha256'),('prompt_path','prompt_sha256'),('raw_artwork_path','raw_artwork_sha256'),
                        ('artwork_path','artwork_sha256')):artifact(row[path_key],row[hash_key])
                artifact(edit/'seam_edit_attempt_01.log',row['cli_log_sha256'])
            call=dict(request_fingerprint=fingerprint,model_requested=row['model_requested'],status=row['status'],
                attempted_semantic_calls=1,request_sha256=sha(request_path),source_svg_sha256=request['source_svg_sha256'],
                seeded_image_sha256=row.get('seeded_image_sha256'),api_mask_sha256=row.get('api_mask_sha256'))
            if fingerprint in images:_require(images[fingerprint]==call,'Copied image-request identity has contradictory evidence.')
            else:images[fingerprint]=call

        review_dir=folder/'seam_rescue/visual_review';attempt_path=review_dir/'visual_review_attempt.json'
        if attempt_path.exists():
            attempt=record(attempt_path);request_path=review_dir/'visual_review_request.json';job=record(request_path)
            fingerprint=digest(job)
            _require(attempt.get('request_fingerprint')==fingerprint and attempt.get('model_requested')=='gpt-5.4-2026-03-05' and
                     attempt.get('maximum_semantic_review_calls')==1,'Prior review request/model/budget evidence differs.')
            response=review_dir/'visual_review_response.json';receipt_path=review_dir/'visual_review_receipt.json'
            if response.exists():artifact(response,attempt.get('response_sha256'))
            if receipt_path.exists():
                receipt=record(receipt_path)
                _require(receipt.get('status')=='completed' and receipt.get('paid_calls')==1 and
                         receipt.get('model_requested')==receipt.get('model_returned')==attempt['model_requested'] and
                         receipt.get('request_fingerprint')==fingerprint,'Prior completed-review receipt differs.')
                artifact(request_path,receipt['request_sha256']);artifact(response,receipt['response_sha256'])
                artifact(review_dir/'visual_review_result.json',receipt['result_sha256'])
            call=dict(request_fingerprint=fingerprint,model_requested=attempt['model_requested'],status=attempt.get('status'),
                attempted_semantic_calls=1,request_sha256=sha(request_path),source_svg_sha256=request['source_svg_sha256'])
            if fingerprint in reviews:_require(reviews[fingerprint]==call,'Copied review-request identity has contradictory evidence.')
            else:reviews[fingerprint]=call
        else:
            _require(not (review_dir/'visual_review_receipt.json').exists() and not (review_dir/'visual_review_response.json').exists(),
                     'Prior review response/receipt lacks attempted-call provenance.')

    runtime=verify_origin_runtime(prior_run,source_snapshot);files.update(runtime['source_files'])
    origin_report=prior_run/'cases'/case_id/'report.json'
    return dict(schema='riskscribe.prior_model_history.v1',case_id=case_id,origin_run=str(prior_run),
        origin_report_path=str(origin_report),origin_report_sha256=sha(origin_report) if origin_report.exists() else None,
        source_svg_sha256=current_cache['source_svg_sha256'],source_input_sha256=current_cache['input_sha256'],
        source_snapshot=str(Path(source_snapshot).resolve()),origin_runtime_evidence=runtime,
        source_runs=sorted(str(path) for path in roots),source_files=dict(sorted(files.items())),
        image_request_fingerprints=sorted(images),review_request_fingerprints=sorted(reviews),
        prior_image_fingerprints=sorted(images),prior_review_fingerprints=sorted(reviews),
        image_calls=[images[key] for key in sorted(images)],review_calls=[reviews[key] for key in sorted(reviews)],
        prior_masked_image_edits=len(images),prior_visual_reviews=len(reviews),api_calls=0,
        history_only=True,rescued_artwork_reused=False,geometry_reuse_authorized=False,
        source_attempt_equality_required=False,prior_visual_approval_inferred=False)


def import_model_history(prior_run,case_id,current_cache,output_case,source_snapshot):
    result=collect_prior_model_history(prior_run,case_id,current_cache,source_snapshot=source_snapshot)
    output=Path(output_case).resolve()
    _require(not output.is_relative_to(Path(prior_run).resolve()),'Never write history into its frozen prior run.')
    path=output/'prior_model_history.json'
    if path.exists():_require(read(path)==result,'Saved prior model-call history changed.')
    else:write(path,result)
    return result


def verify_model_history(receipt,current_cache):
    expected=collect_prior_model_history(receipt['origin_run'],receipt['case_id'],current_cache,source_snapshot=receipt['source_snapshot'])
    _require(receipt==expected,'Prior model-call accounting differs from its independently verified original ledgers.')
    return True
