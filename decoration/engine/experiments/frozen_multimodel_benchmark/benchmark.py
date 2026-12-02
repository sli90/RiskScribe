"""One frozen, instrumented, fresh three-provider benchmark invocation.

No API call or process is started on import. Paid work is allowed only after
the complete source/configuration/environment snapshot has been created.
"""
from __future__ import annotations
import sys
sys.dont_write_bytecode=True
from pathlib import Path
from datetime import datetime,timezone
import argparse,json,os,shutil,subprocess,uuid
import providers as p
import timing, timing_report, freeze

HERE=Path(__file__).resolve().parent
PIPELINE=HERE.parents[1]
WORKSPACE=PIPELINE.parent
OUTPUTS=PIPELINE/'outputs'
NO_WINDOW=getattr(subprocess,'CREATE_NO_WINDOW',0)

def now():return datetime.now(timezone.utc).isoformat()

def validate(args):
    root=Path(args.output).resolve();archive=Path(args.archive).resolve()
    if not root.is_relative_to(OUTPUTS.resolve()) or not root.name.startswith('frozen_multimodel_'):
        raise ValueError('Choose an isolated frozen_multimodel_* output below Clearvis_pipeline/outputs.')
    if not archive.is_file():raise FileNotFoundError(archive)
    if os.name!='nt':raise ValueError('The supervised benchmark uses the Windows CPU watchdog.')
    if (root/'.run.lock').exists() or (root/'.benchmark.lock').exists():raise ValueError('A controller already owns this output.')
    if not args.prepare_only:
        if not args.allow_api_calls:raise ValueError('A paid benchmark requires --allow-api-calls.')
        if root.exists() and any(root.iterdir()):raise ValueError('A clean benchmark needs a new empty output directory.')
    return root,archive

def source_specs(archive):
    directories=['unified_editorial_pipeline','adaptive_decoration_v2','generalized_template_fit',
        'nonblocking_component_backing','automatic_decoration','editorial_spread_pilot']
    # Runtime measurement/browser caches are derived artifacts. Enumerate
    # executable/configuration directories explicitly, never their tmp trees.
    specs=[{'path':HERE,'patterns':['*.py','*.ps1','*.json','*.md'],'recursive':False},archive,p.CLI]
    specs.extend({'path':HERE.parent/name,'patterns':['*.py','*.json','*.js','*.cjs','*.css','*.ttf','*.otf'],'recursive':False} for name in directories)
    specs.extend({'path':HERE.parent/name/'budget_bootstrap','patterns':['*.py','*.json'],'recursive':False}
        for name in ['unified_editorial_pipeline','editorial_spread_pilot'])
    specs.append({'path':HERE.parent/'automatic_decoration/web','patterns':['*.html','*.js','*.css'],'recursive':False})
    return specs

def configuration(archive):
    return {'schema':'riskscribe.frozen_multimodel.protocol.v1','archive':str(archive),
        'archive_sha256':p.sha(archive),'cases':[f'case_{i:02d}' for i in range(1,21)],
        'profiles':list(p.PROFILES.values()),'workflow_workers':4,'cpu_workers':2,
        'cpu_stage_wall_seconds':600,'font_floor_relaxation':.15,'solver_seconds':30,
        'joint_repair_solver_seconds':45,'budgets':{'art_direction':1,'initial_artwork':1,
            'conditional_repair':1,'final_visual_reviews':2},'transport_retries':0,
        'full_page_quality_regenerations':0,'development_recovery_flags':False,
        'unexpected_case_errors':'terminal recorded failures; never patch code midrun',
        'timing_scope':'fresh source preparation through final independent audit and image packages',
        'timing_interpretation':'API client/CLI roundtrip, CPU execution and queue waiting; not server-only inference',
        'native_acceptance_unchanged':True,'source_authority':'20_cases_without_labels.zip only'}

def command_stage(command,log,environment,stage):
    with timing.span(stage,kind='supervision') as measured:
        with Path(log).open('w',encoding='utf-8') as stream:
            result=subprocess.run(command,cwd=str(WORKSPACE),env=environment,
                stdout=stream,stderr=subprocess.STDOUT,creationflags=NO_WINDOW)
        measured.annotate(returncode=result.returncode)
    if result.returncode:raise RuntimeError(stage+' failed; see '+str(log))
    return result

def finalize(root):
    """CPU-only postpass; never call a model or alter a per-case artifact."""
    freeze.assert_frozen(root)
    import audit_results,reporting
    with timing.span('independent_artifact_audit',kind='audit'):
        audit=audit_results.audit(root)
    approved_jobs=[j for j in (p.read(path) for path in (root/'jobs').glob('*/*/job.json')) if j.get('approved')]
    audit_ready=(audit['pipeline_approvals_inspected']==len(approved_jobs)
        and audit['artifact_audit_passes']==len(approved_jobs)
        and not audit['artifact_audit_failures'] and not audit['approvals_with_unverified_evidence']
        and not audit['conditional_repair_budget_violations'])
    paths=sorted((root/'jobs').glob('*/*/job.json'));jobs=[p.read(path) for path in paths]
    complete=len(jobs)==60 and all(j.get('terminal') for j in jobs)
    release={'schema':'riskscribe.frozen_multimodel.release.v1','released_at_utc':now(),
        'all_60_outcomes_recorded':complete,'approval_artifact_audit_passed':audit_ready,
        'approved':len(approved_jobs),'native_png_exports':sum(bool(j.get('final',{}).get('png')) and Path(j['final']['png']).is_file() for j in jobs),
        'independent_audit_sha256':p.sha(root/'independent_audit.json'),
        'job_sha256':{str(path.relative_to(root)):p.sha(path) for path in paths},
        'freeze_check':freeze.verify_frozen(root),'model_calls_during_postpass':0}
    if complete and audit_ready:
        p.write(root/'FINAL_EXPORTS_READY.json',release)
    with timing.span('final_gallery_and_packages',kind='packaging'):
        summary=reporting.build(root,contact_sheets=True,package=complete and audit_ready)
    packages=summary.get('packages',[])
    release['package_sha256']={row['profile_id']:row.get('sha256') for row in packages}
    release['packages_created']=len(packages)==3 and all(row.get('archive') for row in packages)
    release['status']='complete' if complete and audit_ready and release['packages_created'] else 'incomplete_or_audit_failed'
    p.write(root/'DELIVERY_VALIDATION.json',release)
    return release

def execute(args):
    root,archive=validate(args)
    root.mkdir(parents=True,exist_ok=True)
    lock=root/'.benchmark.lock'
    identity=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')+'_'+uuid.uuid4().hex[:10]
    fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY);os.write(fd,str(os.getpid()).encode());os.close(fd)
    invocation=root/'supervision_invocations'/identity;invocation.mkdir(parents=True,exist_ok=False)
    timing.configure(root,identity,redactor=p.safe_error)
    state={'schema':'riskscribe.frozen_multimodel.supervision.v1','run_id':identity,
        'started_at_utc':now(),'status':'starting','workflow_workers':4,'cpu_workers':2,
        'prepare_only':args.prepare_only,'code_changed_midrun':False}
    environment=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',RISKSCRIBE_COMPARISON_CPU_WORKERS='2',
        OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    environment.update(timing.child_environment())
    watches=[];controller=None;returncode=1
    p.write(root/'BENCHMARK_STATUS.json',state)
    try:
        if not args.prepare_only:
            frozen=freeze.create_manifest(root,source_specs(archive),configuration(archive))
            environment['RISKSCRIBE_FROZEN_ROOT']=str(root)
            environment['RISKSCRIBE_EXPECTED_FREEZE_SHA']=frozen['manifest_sha256']
            state['freeze_manifest_sha256']=frozen['manifest_sha256']
        with timing.span('benchmark',kind='batch_wall'):
            prepare=[sys.executable,str(HERE/'run.py'),'--output',str(root),'--archive',str(archive),'--prepare-only']
            command_stage(prepare,invocation/'prepare.log',environment,'source_preparation')
            if args.prepare_only:
                state['status']='prepared_no_model_calls';returncode=0
            else:
                freeze.assert_frozen(root)
                state['prepared_input_manifest_sha256']=p.sha(root/'prepared_input_hashes.json')
                environment['RISKSCRIBE_EXPECTED_PREPARED_SHA']=state['prepared_input_manifest_sha256']
                command_stage([sys.executable,str(HERE/'preflight.py'),'--output',str(root)],
                    invocation/'preflight.log',environment,'provider_preflight')
                freeze.assert_frozen(root)
                powershell=shutil.which('powershell.exe') or 'powershell.exe'
                watch_command=[powershell,'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-WindowStyle','Hidden',
                    '-File',str(HERE/'cpu_watchdog.ps1'),'-Output',str(root),'-DeadlineSeconds','600','-PollSeconds','10','-MaxWatchMinutes','180']
                def start_watchdog():
                    stream=(invocation/'watchdog.log').open('a',encoding='utf-8')
                    try:child=subprocess.Popen(watch_command,cwd=str(WORKSPACE),env=environment,stdout=stream,stderr=subprocess.STDOUT,creationflags=NO_WINDOW)
                    finally:stream.close()
                    watches.append(child);return child
                watcher=start_watchdog()
                try:
                    watcher.wait(timeout=.5)
                    raise RuntimeError('CPU watchdog rejected the frozen scope before paid dispatch.')
                except subprocess.TimeoutExpired:pass
                command=[sys.executable,str(HERE/'run.py'),'--output',str(root),'--archive',str(archive),'--allow-api-calls','--workers','4']
                with (invocation/'controller.log').open('w',encoding='utf-8') as stream:
                    controller=subprocess.Popen(command,cwd=str(WORKSPACE),env=environment,stdout=stream,stderr=subprocess.STDOUT,creationflags=NO_WINDOW)
                state.update(status='running',controller_pid=controller.pid);p.write(root/'BENCHMARK_STATUS.json',state)
                while True:
                    try:state['controller_returncode']=controller.wait(timeout=10);break
                    except subprocess.TimeoutExpired:
                        if watcher.poll() is not None:watcher=start_watchdog()
                freeze.assert_frozen(root)
                state['delivery']=finalize(root)
                state['status']='complete' if state['delivery']['status']=='complete' and state['controller_returncode']==0 else 'incomplete_or_failed'
                returncode=0 if state['status']=='complete' else 1
    except Exception as exc:
        state.update(status='failed',error=p.safe_error(exc),error_type=type(exc).__name__)
        if isinstance(exc,freeze.FreezeMismatch):state['protocol_violation_detected']=True
        returncode=1
    finally:
        active=controller is not None and controller.poll() is None
        state['controller_still_active']=active;state['finished_at_utc']=now()
        if (root/freeze.MANIFEST_NAME).is_file():
            check=freeze.verify_frozen(root)
            state['final_freeze_check']=check
            state['code_changed_midrun']=bool(check.get('changed_paths') or check.get('missing_paths') or check.get('added_paths') or check.get('retargeted_paths'))
            if not check.get('passed'):state.update(status='failed',protocol_violation_detected=True);returncode=1
        if not active:
            p.write(root/'comparison_supervision_done.json',{'status':state['status'],'run_id':identity,'finished_at_utc':state['finished_at_utc']})
            for watcher in watches:
                if watcher.poll() is None:
                    try:watcher.wait(timeout=15)
                    except subprocess.TimeoutExpired:watcher.terminate();watcher.wait(timeout=5)
            lock.unlink(missing_ok=True)
        p.write(invocation/'result.json',state);p.write(root/'BENCHMARK_STATUS.json',state)
        timing_report.build(root,run_id=identity)
    print(json.dumps(state,ensure_ascii=False),flush=True)
    return returncode

def parser():
    value=argparse.ArgumentParser(description=__doc__)
    value.add_argument('--output',required=True)
    value.add_argument('--archive',default=str(WORKSPACE/'20_cases_without_labels.zip'))
    value.add_argument('--prepare-only',action='store_true')
    value.add_argument('--allow-api-calls',action='store_true')
    return value

def main(argv=None):
    try:return execute(parser().parse_args(argv))
    except Exception as exc:
        print(json.dumps({'status':'refused_before_run','error':p.safe_error(exc)}),flush=True);return 2

if __name__=='__main__':raise SystemExit(main())
