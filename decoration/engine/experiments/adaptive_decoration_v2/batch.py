"""Run a gated pilot before expanding the adaptive workflow to all cases."""
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
import os
from pathlib import Path
import subprocess
import sys
from provenance import read,write,sha,snapshot_parent,cached_case,immutable_copy,runtime_hashes,now
from reporting import summarize,gallery,audit,package

HERE=Path(__file__).resolve().parent
PILOT=('case_03','case_04','case_06','case_19','case_08','case_13','case_14','case_11','case_18')
REVIEW_CACHED=('case_04','case_08','case_13','case_14','case_18')
NEAR_MISSES=('case_07','case_15','case_20')
PRESERVED_APPROVALS=('case_03','case_04','case_06','case_07','case_11','case_13','case_19')
REBUILD_FAILED=('case_15','case_08','case_14','case_18','case_20')
PENDING_PRIORITY=('case_01','case_02','case_09')
PENDING_DENSE=('case_05','case_10','case_12','case_16','case_17')

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source-run',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
    p.add_argument('--calibration',type=Path,action='append');p.add_argument('--phase',choices=('stage1','pilot','all','fast','full20'),default='stage1')
    p.add_argument('--approved-run',type=Path,help='Preserve the seven previously approved run05 exports without model calls.')
    p.add_argument('--approved-source-snapshot',type=Path)
    p.add_argument('--source-preflight',type=Path)
    p.add_argument('--reuse-rescued-run',type=Path,help='Cached pilot artwork/native composites for the fast final-review batch.')
    p.add_argument('--native-diagnostics',type=Path)
    p.add_argument('--seam-cache',type=Path,help='Preserved pilot containing reusable masked edit jobs.')
    p.add_argument('--allow-seam-edits',action='store_true');p.add_argument('--workers',type=int,default=3,choices=(1,2,3));a=p.parse_args()
    source=a.source_run.resolve();root=a.output.resolve();root.mkdir(parents=True,exist_ok=True)
    snapshot_parent(source,root);immutable_copy(HERE/'policy.json',root/'policy.json')
    cases=[cached_case(source,row['case_id']) for row in read(source/'batch_manifest.json')['cases']]
    target=root/'batch_manifest.json'
    manifest=dict(schema='riskscribe.adaptive_batch.v2',source_run=str(source),cases=cases,case_count=len(cases),
                  schema_routes=['stage1_native_pass','stage2_seam_rescue_pass'],new_full_page_generations=0)
    if target.exists() and read(target)!=manifest:raise ValueError('Batch reuse inputs changed.')
    write(target,manifest)
    freeze=root/'adaptive_runtime_freeze.json';hashes=runtime_hashes()
    if freeze.exists() and read(freeze)['files']!=hashes:raise ValueError('Adaptive runtime changed after run initialization.')
    if not freeze.exists():write(freeze,dict(captured_at=now(),files=hashes))
    def invoke(identity,phase,*,reuse=False,rebuild=False,preserve=False):
        folder=root/'cases'/identity;folder.mkdir(parents=True,exist_ok=True)
        command=[sys.executable,str(HERE/'workflow.py'),'--source-run',str(source),'--output',str(root),'--case',identity,'--phase',phase]
        for calibration in a.calibration or []:command+=['--calibration',str(calibration.resolve())]
        if preserve:
            command+=['--preserve-approved-run',str(a.approved_run.resolve()),'--approved-source-snapshot',str(a.approved_source_snapshot.resolve())]
        elif reuse:
            command+=['--reuse-rescued-run',str(a.reuse_rescued_run.resolve()),'--native-diagnostics',str(a.native_diagnostics.resolve())]
        elif a.phase=='full20':
            command+=['--prior-model-run',str(a.approved_run.resolve()),'--prior-model-source-snapshot',str(a.approved_source_snapshot.resolve())]
        elif a.seam_cache and a.phase!='full20':command+=['--seam-cache',str(a.seam_cache.resolve())]
        if a.source_preflight:command+=['--source-preflight',str(a.source_preflight.resolve())]
        if rebuild:command+=['--rebuild-seams']
        if a.allow_seam_edits:command+=['--allow-seam-edits']
        env=dict(os.environ,OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
        with (folder/'execution.log').open('a',encoding='utf-8') as stream:subprocess.run(command,stdout=stream,stderr=subprocess.STDOUT,env=env)
        return identity
    def group(ids,phase,**options):
        with ThreadPoolExecutor(max_workers=a.workers) as pool:
            futures=[pool.submit(invoke,identity,phase,**options) for identity in ids]
            for future in as_completed(futures):
                future.result()
                # Shared batch reports have one writer even while case workers
                # finish together; individual cases own separate directories.
                result=summarize(root);print(result['status_counts'],result['completion_routes'],flush=True)
    pilot=[identity for identity in PILOT if any(c['case_id']==identity for c in cases)]
    if a.phase=='full20':
        if not a.approved_run or not a.approved_source_snapshot:
            raise ValueError('Full20 evaluation requires approved export provenance and its frozen source snapshot.')
        identities={case['case_id'] for case in cases}
        requested=set(PRESERVED_APPROVALS+REBUILD_FAILED+PENDING_PRIORITY+PENDING_DENSE)
        if identities!=requested:raise ValueError('The requested full20 cohort differs from the input manifest.')
        prior={path.parent.name for path in (a.approved_run/'cases').glob('*/report.json') if read(path).get('status')=='completed'}
        if prior!=set(PRESERVED_APPROVALS):raise ValueError('Approved origin cohort differs from the seven authorized exports.')
        group(PRESERVED_APPROVALS,'all',preserve=True)
        preserved=summarize(root)
        if any(row['status']!='completed' for row in preserved['cases'] if row['case_id'] in PRESERVED_APPROVALS):
            raise ValueError('An approved export could not be preserved; no new model calls started.')
        # Every nonapproved case starts from a selected original cached painting.
        # No failed rescued background is passed to these fresh edit jobs.
        group(REBUILD_FAILED,'all',rebuild=True)
        group(PENDING_PRIORITY,'all')
        group(PENDING_DENSE,'all')
        result=gallery(root);proof=audit(root)
        write(root/'full20_outcome.json',dict(schema='riskscribe.full20_adaptive_outcome.v1',
            evaluated_case_count=len(cases),preserved_case_ids=list(PRESERVED_APPROVALS),
            rebuilt_case_ids=list(REBUILD_FAILED),pending_cases_evaluated=list(PENDING_PRIORITY+PENDING_DENSE),
            status_counts=result['status_counts'],completion_routes=result['completion_routes'],
            count_pending=proof['count_pending'],integrity_audit=proof['status'],full_page_generations=0))
        package(root)
        return 0 if proof['status']=='passed' and proof['count_pending']==0 else 2
    if a.phase=='fast':
        if not a.reuse_rescued_run or not a.native_diagnostics or not a.seam_cache:
            raise ValueError('Fast verification requires the preserved rescue run, independent diagnostics, and seam history.')
        for case in cases:
            if not any((path/case['case_id']/'SUMMARY.json').is_file() for path in a.calibration or []):
                raise ValueError('Fast verification requires completed CPU calibration for '+case['case_id'])
        group([case['case_id'] for case in cases],'stage1')
        # The requested sequence is deliberate: bridged case06, then five
        # cached final composites, then the three one-component near misses.
        invoke('case_06','all',rebuild=True)
        group(REVIEW_CACHED,'all',reuse=True)
        result=gallery(root);proof=audit(root)
        tested=('case_06',*REVIEW_CACHED)
        approvals=[row['case_id'] for row in result['cases'] if row['case_id'] in tested and
                   row['status']=='completed' and row['completion_route']=='stage2_seam_rescue_pass']
        gate=dict(schema='riskscribe.final_composite_fast_gate.v1',tested_cases=list(tested),
            approved_cases=approvals,approval_rate=len(approvals)/len(tested),previous_approval_rate=0,
            positive_approval_rate_required=True,passed=bool(approvals) and proof['status']=='passed',
            native_and_WCAG_requirements_unchanged=True,full_page_generations=0)
        write(root/'fast_verification_gate.json',gate)
        if gate['passed']:
            group(NEAR_MISSES,'all')
            result=gallery(root);proof=audit(root)
        package(root)
        return 0 if gate['passed'] and proof['status']=='passed' else 2
    group(pilot,'stage1' if a.phase=='stage1' else 'all')
    result=gallery(root);proof=audit(root)
    if a.phase=='all':
        completed={r['case_id'] for r in result['cases'] if r['status']=='completed'}
        if not set(pilot)<=completed or proof['status']!='passed':
            write(root/'pilot_gate.json',dict(passed=False,reason='Pilot must pass technical, ownership and integration gates before expansion.'))
            package(root);return 2
        write(root/'pilot_gate.json',dict(passed=True,pilot_cases=pilot))
        group([c['case_id'] for c in cases if c['case_id'] not in pilot],'all')
        result=gallery(root);proof=audit(root)
    package(root)
    return 0 if proof['status']=='passed' else 2
if __name__=='__main__':raise SystemExit(main())
