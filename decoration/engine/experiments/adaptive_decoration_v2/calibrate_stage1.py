"""CPU-only, resumable calibration of immutable cached paintings.

Never calls an LLM/image service or writes to the source run. Diagnostics are
kept separate from publishable run04 exports. A native pass still requires the
original independent validator and OCR gate before it is recorded as a pass.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ProcessPoolExecutor,as_completed
import hashlib
import json
from pathlib import Path
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import adaptive_native as n
import validation


def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')


def cached_artworks(case):
    reuse=case/'generation_reuse.json'
    if reuse.is_file():
        rows=read(reuse)['artworks_in_original_attempt_order']
        result=[dict(attempt=row['semantic_attempt'],path=row['path'],sha256=row['sha256']) for row in rows]
    else:
        rows=read(case/'artwork/image_calls.json')
        result=[dict(attempt=row['semantic_attempt'],path=row['artwork_path'],sha256=row['artwork_sha256'])
            for row in rows if row.get('status')=='completed']
    if [row['attempt'] for row in result]!=[1,2]:raise ValueError('Expected exactly two cached semantic attempts.')
    for row in result:
        if sha(row['path'])!=row['sha256']:raise ValueError('Cached artwork digest mismatch.')
    return result


def _case_job_uncached(source_run,output,case_id,relaxations,policy_path=None):
    case=Path(source_run)/'cases'/case_id;destination=Path(output)/case_id
    destination.mkdir(parents=True,exist_ok=True)
    before=sha(case/'prepared/inputs/infographic.svg')
    policy=n._policy(policy_path)
    receipts=[];artworks=cached_artworks(case)
    for relaxation in relaxations:
        for row in artworks:
            label=f"attempt_{row['attempt']:02d}_floor_{round(relaxation*100):02d}"
            fit=destination/label
            receipt_path=destination/(label+'_receipt.json')
            if receipt_path.exists():
                receipt=read(receipt_path)
                if receipt.get('artwork_sha256')!=row['sha256']:raise ValueError('Cached calibration input changed.')
                receipts.append(receipt);continue
            started=time.monotonic()
            print(json.dumps(dict(event='cpu_fitting',case_id=case_id,attempt=row['attempt'],relaxation=relaxation)),flush=True)
            try:
                fitted=n.fit_artwork(row['path'],case/'prepared',fit,relaxation,
                    policy=policy,allow_relaxation=bool(relaxation))
                ocr_path=case/'artwork'/f"artwork_ocr_{row['attempt']:02d}.json"
                # Prior run03 performed deterministic OCR on these exact bytes.
                ocr=read(ocr_path) if ocr_path.exists() else dict(status='not_checked')
                verified=None;selected=None
                if fitted.get('passed') is True:
                    for color_attempt,target in enumerate((6.,9.,15.),1):
                        synced=destination/f'{label}_contrast_{color_attempt:02d}'
                        import native_ink
                        sync=native_ink.synchronize_ink(case/'prepared/inputs/infographic.svg',fit,synced,row['path'],target_ratio=target,quantitative_target_ratio=target)
                        if sync.get('status')!='passed' and sync.get('passed') is not True:continue
                        verified=validation.validate_fit(synced,case/'prepared/inputs/infographic.svg',row['path'])
                        if verified.get('passed') is True:
                            selected=str(synced);break
                        # Both text and certified chart pigments may need more
                        # headroom. Every retry uses the unchanged validator.
                passed=bool(selected and ocr.get('status')=='passed')
                receipt=dict(schema='riskscribe.stage1_cpu_calibration.v1',case_id=case_id,
                    attempt=row['attempt'],relaxation=relaxation,artwork_path=row['path'],artwork_sha256=row['sha256'],
                    source_svg_sha256=before,fit_dir=str(fit),native_fit=fitted,independent_validation=verified,
                    ocr_reused_from_exact_painting=ocr,stage1_native_pass=passed,
                    validated_candidate_folder=selected if passed else None,
                    unresolved_components=fitted.get('unresolved_components',[r['component_id'] for r in fitted.get('failures',[])]),
                    api_calls=0,elapsed_seconds=round(time.monotonic()-started,3))
            except Exception as error:
                receipt=dict(schema='riskscribe.stage1_cpu_calibration.v1',case_id=case_id,
                    attempt=row['attempt'],relaxation=relaxation,artwork_path=row['path'],artwork_sha256=row['sha256'],
                    source_svg_sha256=before,fit_dir=str(fit),status='exception',error=repr(error),
                    stage1_native_pass=False,api_calls=0,elapsed_seconds=round(time.monotonic()-started,3))
            write(receipt_path,receipt);receipts.append(receipt)
            print(json.dumps(dict(event='cpu_fit_complete',case_id=case_id,attempt=row['attempt'],relaxation=relaxation,
                passed=receipt['stage1_native_pass'],unresolved=receipt.get('unresolved_components'),error=receipt.get('error'))),flush=True)
    if before!=sha(case/'prepared/inputs/infographic.svg'):raise ValueError('Frozen source bytes changed.')
    for row in artworks:
        if sha(row['path'])!=row['sha256']:raise ValueError('Frozen painting changed.')
    result=dict(case_id=case_id,stage1_native_pass=any(row['stage1_native_pass'] for row in receipts),attempts=receipts,
        source_and_artwork_hashes_unchanged=True,api_calls=0)
    write(destination/'SUMMARY.json',result)
    return result


def case_job(source_run,output,case_id,relaxations,policy_path=None):
    from raster_cache import exact_raster_cache
    with exact_raster_cache(n.e) as cache:
        result=_case_job_uncached(source_run,output,case_id,relaxations,policy_path)
    result['exact_raster_cache']=cache.stats()
    write(Path(output)/case_id/'SUMMARY.json',result)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-run',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--case',action='append',dest='cases',required=True)
    parser.add_argument('--relaxations',default='0,0.15')
    parser.add_argument('--workers',type=int,default=2)
    parser.add_argument('--policy',type=Path)
    args=parser.parse_args()
    if args.workers not in (1,2):raise ValueError('Calibration uses at most two workers.')
    if args.output.resolve().is_relative_to(args.source_run.resolve()):raise ValueError('Never write into the frozen source run.')
    relaxations=[float(value) for value in args.relaxations.split(',')]
    if any(value not in (0.,.10,.15) for value in relaxations):raise ValueError('Unsupported bounded relaxation.')
    args.output.mkdir(parents=True,exist_ok=True)
    results=[]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        jobs={pool.submit(case_job,str(args.source_run.resolve()),str(args.output.resolve()),identity,relaxations,str(args.policy.resolve()) if args.policy else None):identity for identity in args.cases}
        for future in as_completed(jobs):
            results.append(future.result())
            write(args.output/'PROGRESS.json',dict(cases=results,api_calls=0))
    baseline={row['case_id']:row for row in read(args.source_run/'failure_breakdown.json')['cases']}
    flips=[row['case_id'] for row in results if row['stage1_native_pass'] and baseline[row['case_id']]['status']!='completed']
    summary=dict(schema='riskscribe.stage1_cpu_calibration_summary.v1',api_calls=0,
        case_count=len(results),stage1_native_passes=sum(row['stage1_native_pass'] for row in results),
        failed_to_stage1_native_pass=flips,flip_count=len(flips),cases=sorted(results,key=lambda row:row['case_id']),
        source_run=str(args.source_run.resolve()),all_source_and_painting_bytes_unchanged=all(row['source_and_artwork_hashes_unchanged'] for row in results))
    write(args.output/'SUMMARY.json',summary)
    print(json.dumps({key:value for key,value in summary.items() if key!='cases'}),flush=True)


if __name__=='__main__':main()
