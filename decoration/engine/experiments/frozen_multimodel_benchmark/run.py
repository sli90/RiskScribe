"""Fresh end-to-end GPT-raster versus Claude-SVG decoration comparison.

The two arms share canonical source, routing and CPU acceptance policy. They
have independent art direction, background creation, one optional seam repair,
and final visual review. Only a full native + painted-surface + review pass is
approved. Earlier paintings and approvals are never adopted as new results.
"""
from __future__ import annotations
import sys
sys.dont_write_bytecode=True
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
import argparse,hashlib,json,os,shutil,subprocess,time,traceback,threading
import providers as p
import prompts
import timing
import freeze

HERE=Path(__file__).resolve().parent;PIPELINE=HERE.parents[1]
DEFAULT=PIPELINE/'outputs/frozen_multimodel_20261128_v4'
SOURCE=DEFAULT/'source_packets'
ARCHIVE=PIPELINE.parent/'20_cases_without_labels.zip'
CASES=[f'case_{i:02d}' for i in range(1,21)]
STATE_LOCK=threading.RLock()
CPU_PROGRAM=HERE/'cpu.py'

def now():return datetime.now(timezone.utc).isoformat()

def cpu_call(command,folder,**kwargs):
    """Each heavy CPU/browser stage is isolated and globally serialized."""
    p.frozen_check()
    folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    expected={'prepare':'case_info.json','bind-direction':'case_info.json','fit':'fit_result.json',
        'prepare-repair':'repair_preparation.json','finish-repair':'repair_result.json','diagnostic-export':'diagnostic_export.json'}[command]
    result=folder/expected
    bindings={}
    for key,value in kwargs.items():
        path=Path(str(value)) if value is not None else None
        bindings[key]={'path':str(path.resolve()),'sha256':p.sha(path)} if path and path.is_file() else str(value) if isinstance(value,Path) else value
    request={'command':command,'arguments':bindings,'cpu_code_sha256':p.sha(HERE/'cpu.py'),
        'python_executable':sys.executable,'python_version':sys.version,'chrome_path':os.getenv('CHROME_PATH')}
    program=HERE/'input_prepare.py' if command=='prepare' else CPU_PROGRAM if command in {'fit','prepare-repair','finish-repair'} else HERE/'cpu.py'
    if program.name=='cpu_preserve_frozen_lines.py':request['cpu_adapter']={'path':str(program),'sha256':p.sha(program),'purpose':'preserve original frozen chart line strokes; unchanged validation guards'}
    elif program.name=='input_prepare.py':request['input_adapter']={'path':str(program),'sha256':p.sha(program)}
    receipt=folder/'cpu_request.json'
    if receipt.exists() and p.read(receipt)!=request:
        old=p.read(receipt)
        # Preparation/theme binding do not execute the fitting algorithm.
        compatible=command in {'prepare','bind-direction'} and old.get('command')==command and old.get('arguments')==bindings
        if not (compatible and result.is_file()):
            return cpu_call(command,folder/('cpu_revision_'+p.digest(request)[:12]),**kwargs)
    if result.exists():
        timing.event('cache_reuse',stage=command,cache_reused=True)
        return dict(p.read(result),_cpu_result_path=str(result))
    p.write(receipt,request)
    actual=folder
    if (folder/'cpu_process.log').exists():
        index=1
        while (folder/f'cpu_retry_{index:02d}').exists():index+=1
        actual=folder/f'cpu_retry_{index:02d}';actual.mkdir()
        p.write(actual/'cpu_request.json',dict(request,recovery_of=str(folder),paid_calls=0))
    args=[sys.executable,str(program),command,'--outdir',str(actual)]
    for key,value in kwargs.items():
        option='--'+key.replace('_','-')
        if value is True:args.append(option)
        elif value is not None:args.extend([option,str(value)])
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    env.update(timing.child_environment())
    # Frozen seam code imports its neighboring planner at call time.
    # Expose that read-only package without editing its historical files.
    env['PYTHONPATH']=str(HERE.parent/'adaptive_decoration_v2')+(os.pathsep+env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    log=actual/'cpu_process.log'
    with timing.resource_slot(p.CPU_LOCK,command,execution_kind='cpu_execution'):
        with log.open('w',encoding='utf-8') as stream:
            proc=subprocess.run(args,stdout=stream,stderr=subprocess.STDOUT,env=env,timeout=1800)
    actual_result=actual/expected
    if not actual_result.is_file():raise RuntimeError('CPU stage failed: '+p.safe_error(log.read_text(encoding='utf-8',errors='replace')[-2000:]))
    value=p.read(actual_result)
    if proc.returncode:value['process_returncode']=proc.returncode
    if actual!=folder:
        value['cpu_recovery']={'original_stage':str(folder),'actual_stage':str(actual),'paid_calls':0}
        p.write(result,value)
    value['_cpu_result_path']=str(actual_result)
    return value

def source_snapshot(root):
    saved=root/'frozen_inputs.json'
    if saved.exists():return p.read(saved)
    files={}
    files[str(ARCHIVE.resolve())]=p.sha(ARCHIVE)
    for case in CASES:
        for path in (SOURCE/'cases'/case/'prepared').rglob('*'):
            if path.is_file():files[str(path.resolve())]=p.sha(path)
    for name in ['unified_editorial_pipeline','adaptive_decoration_v2','generalized_template_fit','nonblocking_component_backing']:
        for path in (HERE.parent/name).glob('*.py'):files[str(path.resolve())]=p.sha(path)
    p.write(saved,files);return files

def prepare(root,archive=None):
    global SOURCE,ARCHIVE
    if archive is not None:ARCHIVE=Path(archive).resolve()
    root=Path(root).resolve()
    if not root.is_relative_to((PIPELINE/'outputs').resolve()) or not root.name.startswith('frozen_multimodel_'):
        raise ValueError('Use a new, isolated full-pipeline comparison output.')
    root.mkdir(parents=True,exist_ok=True)
    SOURCE=root/'source_packets'
    import input_prepare
    with timing.span('source_intake',kind='preparation'):
        input_prepare.import_archive(ARCHIVE,root)
    config={'schema':'riskscribe.frozen_multimodel.v1','cases':CASES,'profiles':list(p.PROFILES.values()),'planned_case_runs':len(CASES)*len(p.PROFILES),
        'source_archive':str(ARCHIVE),'source_archive_sha256':p.sha(ARCHIVE),
        'source_run':str(SOURCE.resolve()),'same_geometry_and_source':True,'same_cpu_policy':True,
        'fresh_artwork_required':True,'prior_approved_reuse':False,'text_free_guides':True,
        'method_note':'OpenAI and Gemini raster generation versus Claude SVG-code generation rendered by Python/Chromium; full workflows with same-provider direction/review and common native validation.',
        'budgets_per_case':{'art_direction':1,'initial_artwork':1,'conditional_seam_repair':1,'final_visual_reviews':2},
        'max_stage_dispatches':len(CASES)*len(p.PROFILES)*5,'max_gpt_image_calls':40,'transport_retries':0,'image_regenerations':0,
        'workflow_workers':4,'cpu_workers':2,'code_frozen_for_paid_run':True,'unexpected_errors_are_terminal_outcomes':True,
        'approval_requires':['exact_original_canonical_content','native_geometry','chromium','pixel_wcag','actual_painted_surface_containment','provider_final_composite_review'],
        'no_original_position_fallback_approval':True,'human_per_case_changes':False,'corrected_templates_claimed':False}
    file=root/'experiment.json'
    if file.exists() and p.read(file)!=config:raise ValueError('This run configuration changed; use a new run directory.')
    p.write(file,config);source_snapshot(root)
    for case in CASES:
        with timing.context(case=case):cpu_call('prepare',root/'inputs'/case,case_id=case,source_run=SOURCE)
    input_prepare.build_references(root)
    # Fingerprint only after all shared prepared sources and geometry exist.
    manifest={str(path.resolve()):p.sha(path) for path in (root/'inputs').rglob('*') if path.is_file()}
    prepared_hashes=root/'prepared_input_hashes.json'
    if prepared_hashes.exists() and p.read(prepared_hashes)!=manifest:raise ValueError('Prepared shared input bytes changed.')
    p.write(prepared_hashes,manifest)
    p.write(root/'run_status.json',{'status':'prepared','case_count':len(CASES),'profiles':list(p.PROFILES),'image_calls':0,'updated_at':now()})
    return root,config

def records(root):
    """A ledger is counted once, independently of resumptions/job copies."""
    rows=[]
    for file in (root/'jobs').rglob('ledger.json'):
        row=p.read(file);rows.append({'path':str(file),**row})
    for file in (root/'jobs').rglob('masked_image_calls.json'):
        for row in p.read(file):rows.append({'path':str(file),'api_calls':row.get('application_image_calls',1),'purpose':'raster_seam_edit',**row})
    return rows

def diagnostics(fit):
    proof=fit.get('independent_validation') or {};folder=fit.get('validated_candidate_folder')
    browser=p.read(Path(folder)/'browser_validation.json') if folder and (Path(folder)/'browser_validation.json').exists() else {}
    return {'canonical':bool(fit.get('original_canonical_audit',{}).get('passed')),
        'chromium':bool(browser.get('passed')),'geometry':bool(browser.get('passed') and not proof.get('overlap_pairs')),
        'contrast':bool(proof.get('passed')),'painted_surface_containment':bool(fit.get('painted_surface_containment',{}).get('passed')),
        'text_pass_fraction':min((c.get('text_contrast',{}).get('passing_fraction',0) for c in proof.get('components',[])),default=None),
        'quantitative_pass_fraction':min((q.get('contrast',{}).get('passing_fraction',0) for c in proof.get('components',[]) for q in c.get('quantitative_contrast',[])),default=None)}

def review_ledgers(folder):
    """Count durable dispatches, including reviews under CPU revision folders."""
    return sorted({path.resolve() for path in Path(folder).glob('review_*/**/ledger.json')})


def verify_cached_art(record,required=()):
    """Check saved artifact bindings without entering a provider or renderer."""
    for stem in required:
        if not record.get(stem+'_path') or not record.get(stem+'_sha256'):
            raise ValueError('Cached artwork has no durable hash binding: '+stem)
    for key,value in record.items():
        if not key.endswith('_path') or not value:continue
        expected=record.get(key[:-5]+'_sha256')
        if expected and (not Path(value).is_file() or p.sha(value)!=expected):
            raise ValueError('Cached artwork artifact changed: '+str(value))
    render=record.get('renderer') or {}
    for key,expected in [('artwork_svg_path',render.get('svg_sha256')),('raw_background_path',render.get('png_sha256'))]:
        if expected and (not record.get(key) or p.sha(record[key])!=expected):
            raise ValueError('Cached artwork render binding changed: '+key)


def review(profile,info,fit,art,folder):
    folder=Path(folder)
    hashes={'final_png_sha256':p.sha(fit['final_png_path']),'final_svg_sha256':p.sha(fit['final_svg_path']),'background_sha256':p.sha(art)}
    old_path=folder/'review.json'
    if old_path.exists():
        previous=p.read(old_path)
        if all(previous.get(key)==value for key,value in hashes.items()) and previous.get('requested_model')==profile['reasoning_model']:
            return dict(previous,review_path=str(old_path),exact_artifact_review_reused=True)
        folder=folder/('cpu_revision_'+p.digest(hashes)[:12])
    ledgers=[x for parent in folder.parents if parent.name==info['case_id'] for x in review_ledgers(parent)]
    if not (folder/'ledger.json').exists() and len(ledgers)>=2:raise ValueError('This case already used its two final-review dispatches; no automatic third call.')
    text,receipt=p.text_call(profile,'visual_review',prompts.REVIEW_SYSTEM,prompts.review_prompt(info,profile,fit),folder,
        images=[art,fit['final_png_path']],max_tokens=3000)
    value=prompts.validate_review(p.json_text(text),info)
    value.update(requested_model=profile['reasoning_model'],returned_model=receipt.get('returned_model'),
        final_png_sha256=p.sha(fit['final_png_path']),final_svg_sha256=p.sha(fit['final_svg_path']),
        background_sha256=p.sha(art),api_receipt=receipt,contains_native_content=True)
    value['review_path']=str(folder/'review.json')
    p.write(Path(folder)/'review.json',value);return value

def select_final(job,fit,art):
    job['final']={'png':fit['final_png_path'],'svg':fit['final_svg_path']}
    job['final_candidate_lineage']={'background_path':str(art),'background_sha256':p.sha(art),
        'fit_dir':fit.get('fit_dir'),'validated_candidate_folder':fit.get('validated_candidate_folder'),
        'independent_proof_path':fit.get('independent_proof_path'),'canonical_audit_path':fit.get('canonical_audit_path'),
        'diagnostics':diagnostics(fit)}

def run_case(root,profile,case,retry_cpu_failures=False,recheck_cpu_revision=False,resume_generated_svg=False,retry_frozen_chart_style=False,queue_token=None):
    with timing.context(profile=profile['id'],case=case):
        if queue_token:timing.workflow_started(queue_token)
        with timing.span('complete_workflow',kind='workflow'):
            return _run_case(root,profile,case,retry_cpu_failures,recheck_cpu_revision,resume_generated_svg,retry_frozen_chart_style)

def _run_case(root,profile,case,retry_cpu_failures=False,recheck_cpu_revision=False,resume_generated_svg=False,retry_frozen_chart_style=False):
    p.frozen_check()
    if os.getenv('RISKSCRIBE_FROZEN_ROOT'):
        expected=p.read(root/'prepared_input_hashes.json')
        changed=[name for name,value in expected.items() if not Path(name).is_file() or p.sha(name)!=value]
        if changed:raise ValueError('Frozen prepared input bytes changed: '+str(changed))
    folder=root/'jobs'/profile['id']/case;folder.mkdir(parents=True,exist_ok=True)
    job_path=folder/'job.json'
    saved={}
    if job_path.exists():
        saved=p.read(job_path)
        if saved.get('terminal'):
            for key,expected in saved.get('final_hashes',{}).items():
                path=saved.get('final',{}).get(key)
                if not path or not Path(path).is_file() or p.sha(path)!=expected:raise ValueError('A terminal result artifact changed: '+str(path))
            cpu_failure=saved.get('status')=='stage_failed' and saved.get('failed_stage') in {'bind_direction','initial_native_fit','cpu_infrastructure_retry','stage2_prepare','stage2_refit_and_validation','diagnostic_export'}
            direction_ledger=folder/'direction'/'ledger.json'
            if saved.get('status')=='stage_failed' and saved.get('failed_stage')=='art_direction' and direction_ledger.is_file():
                cpu_failure=p.read(direction_ledger).get('status')=='completed'
            cpu_revision=recheck_cpu_revision and saved.get('cpu_code_sha256')!=p.sha(HERE/'cpu.py')
            art_ledger=folder/'art'/'ledger.json'
            svg_failure=resume_generated_svg and profile['id']=='claude' and saved.get('status')=='stage_failed' and saved.get('failed_stage')=='background_generation' and art_ledger.is_file() and p.read(art_ledger).get('status')=='completed'
            frozen_style_failure=retry_frozen_chart_style and 'Frozen native chart geometry or paint changed' in str((saved.get('fit') or {}).get('infrastructure_error',''))
            if not ((retry_cpu_failures and cpu_failure) or cpu_revision or svg_failure or frozen_style_failure):return saved
            history=folder/'history'/('cpu_failure_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')+'.json')
            p.write(history,saved)
    block=root/'provider_blocks'/f"{profile['id']}.json"
    if block.exists():
        job={'case_id':case,'profile_id':profile['id'],'profile':profile,'method':profile['method'],'terminal':True,'status':'stage_failed','failed_stage':'provider_unavailable','error':'Provider stopped after a recorded authentication/credit failure.','approved':False,'final':{},'diagnostics':{},'stages':{},'created_at':now(),'manual_per_case_edits':False}
        p.write(job_path,job)
        return job
    started=time.monotonic();info=p.read(root/'inputs'/case/'case_info.json')
    job={'case_id':case,'profile_id':profile['id'],'profile':profile,'status':'running','approved':False,'terminal':False,
        'stages':{},'final':{},'diagnostics':{},'manual_per_case_edits':False,'original_position_fallback_approved':False,
        'method':profile['method'],'created_at':now()}
    job['cpu_code_sha256']=p.sha(HERE/'cpu.py')
    if CPU_PROGRAM.name!='cpu.py':job['cpu_adapter']={'path':str(CPU_PROGRAM),'sha256':p.sha(CPU_PROGRAM),'base_cpu_sha256':job['cpu_code_sha256']}
    p.write(job_path,job)
    def save():
        job['updated_at']=now();p.write(job_path,job)
    def progress(name):
        print(json.dumps({'event':'stage_started','profile':profile['id'],'case':case,'stage':name}),flush=True)
    stage='art_direction';art=None;fit=None
    try:
        resume_cached_repair=bool(retry_frozen_chart_style and saved.get('repair',{}).get('status')=='prepared' and saved.get('repair_art'))
        progress(stage)
        manifest=p.read(Path(info['original_cache']['prepared_dir'])/'canonical_manifest.json')
        direction_path=folder/'direction'/'art_direction.json'
        if resume_cached_repair:
            ledger=p.read(folder/'direction'/'ledger.json')
            if ledger.get('status')!='completed' or not ledger.get('response_path') or p.sha(ledger['response_path'])!=ledger.get('response_sha256'):
                raise ValueError('Cached art-direction response binding changed.')
            direction=prompts.validate_direction(p.json_text(Path(ledger['response_path']).read_text(encoding='utf-8')),manifest)
            if direction!=saved.get('direction') or p.read(direction_path)!=direction:
                raise ValueError('Cached art direction changed.')
            receipt=saved.get('stages',{}).get('art_direction',{}).get('api_receipt',ledger)
        else:
            text,receipt=p.text_call(profile,'art_direction',prompts.DIRECTION_SYSTEM,prompts.direction_prompt(manifest,info),folder/'direction',max_tokens=4500)
            direction=prompts.validate_direction(p.json_text(text),manifest)
            p.write(direction_path,direction)
        job['direction']=direction;job['stages']['art_direction']={'status':'completed','api_receipt':receipt,'path':str(direction_path)}
        if resume_cached_repair:job['stages']['art_direction']['reused_cached_stage']=True
        save()
        stage='bind_direction'
        info=cpu_call('bind-direction',folder/'case',case_info=root/'inputs'/case/'case_info.json',direction=direction_path)
        info_path=Path(info.get('_cpu_result_path',folder/'case'/'case_info.json'))
        stage='background_generation'
        progress(stage)
        if resume_cached_repair:
            art=saved['art'];verify_cached_art(art,('raw_background','native_background'))
            if p.read(folder/'art'/'artwork.json')!=art or art.get('mapping')!=p.provider_canvas(info) or art.get('requested_model')!=profile['art_model']:
                raise ValueError('Cached initial-art metadata changed.')
        else:
            with timing.span('background_generation',kind='art_stage'):
                art=p.generate_art(profile,info,direction,folder/'art',prompts.artwork_prompt(direction))
        job['art']=art;job['raw_background_path']=art['raw_background_path'];job['artwork_svg_path']=art.get('artwork_svg_path')
        job['stages'][stage]={'status':'completed','method':profile['method'],'path':art['native_background_path']}
        if resume_cached_repair:job['stages'][stage]['reused_cached_stage']=True
        save()
        repair_used=False;code_repair_used=bool((art.get('svg_code_repair') or {}).get('budget_used'));current_art=art['native_background_path'];last_review=None;seam_skip_reason=None
        if resume_cached_repair:
            # Recover the failed validation stage first. Reviewing an initial
            # raw refit here would waste the one remaining review on a
            # different candidate and strand the already-paid seam edit.
            repair=saved['repair'];edited=saved['repair_art'];verify_cached_art(edited,('artwork',))
            verify_cached_art(repair,('original_artwork',))
            repair_path=Path(repair.get('_cpu_result_path',''))
            if not repair_path.is_file() or any(p.read(repair_path).get(key)!=value for key,value in repair.items() if key!='_cpu_result_path'):
                raise ValueError('Cached repair preparation changed or is missing.')
            repair_used=True;job['repair']=repair;job['repair_art']=edited
            job['stages']['stage2_prepare']={'status':'prepared','reused_cached_stage':True}
            job['stages']['stage2_artwork_repair']={'status':'completed','method':profile['method'],'reused_cached_stage':True};save()
            stage='stage2_refit_and_validation';progress(stage)
            fit=cpu_call('finish-repair',folder/'fit_02',case_info=info_path,repair=repair_path,edited_artwork=edited['artwork_path'])
            current_art=fit.get('artwork_path') or str(folder/'fit_02'/'rescued_artwork.png')
            job['fit']=fit;job['diagnostics']=diagnostics(fit);job['stages'][stage]={'status':'passed' if fit.get('passed') else 'unresolved','resumed_cached_repair':True};save()
        else:
            stage='initial_native_fit';progress(stage)
            fit=cpu_call('fit',folder/'fit_01',case_info=info_path,artwork=art['native_background_path'])
            job['fit']=fit;job['diagnostics']=diagnostics(fit);job['stages'][stage]={'status':'passed' if fit.get('passed') else 'unresolved','unresolved':fit.get('unresolved_components',[])};save()
        if not resume_cached_repair and fit.get('infrastructure_error'):
            # One fresh CPU attempt can recover a browser failure; never spend
            # a paid art-repair budget on a renderer/measurement exception.
            stage='cpu_infrastructure_retry'
            fit=cpu_call('fit',folder/'fit_01_cpu_retry',case_info=info_path,artwork=art['native_background_path'])
            job['fit']=fit;job['diagnostics']=diagnostics(fit);save()
        while True:
            if fit.get('passed'):
                stage='final_visual_review'
                progress(stage)
                index=2 if repair_used else 1
                last_review=review(profile,info,fit,current_art,folder/f'review_{index:02d}')
                job['review']=last_review;job['diagnostics']=diagnostics(fit);select_final(job,fit,current_art)
                job['stages'][stage]={'status':'approved' if last_review['approved'] else 'editorial_issues','path':last_review.get('review_path',str(folder/f'review_{index:02d}'/'review.json'))};save()
                if last_review['approved']:
                    job['approved']=all(job['diagnostics'].get(k) is True for k in ['canonical','chromium','geometry','contrast','painted_surface_containment'])
                    break
                ids=list(dict.fromkeys(x for issue in last_review['issues'] if issue['severity'] in {'major','critical'} for x in issue.get('component_ids',[])))
                if not ids or repair_used:break
                fit=dict(fit,passed=False,unresolved_components=ids,repair_requested_components=ids)
            if repair_used or code_repair_used or fit.get('repair_eligible') is False:break
            cached_repair=saved.get('repair_art') and saved.get('repair',{}).get('status')=='prepared'
            if not cached_repair and len(review_ledgers(folder))>=2:
                seam_skip_reason='final_review_budget_exhausted_before_new_seam_edit'
                break
            stage='stage2_prepare'
            progress(stage)
            repair_folder=folder/'repair';repair_fit_path=Path(fit.get('_cpu_result_path',Path(fit['fit_dir']).parent/'fit_result.json'))
            if cached_repair:
                repair=saved['repair'];edited=saved['repair_art']
                verify_cached_art(edited,('artwork',))
                repair_path=folder/'cpu_recheck_repair.json';p.write(repair_path,repair)
            else:
                if last_review is not None:
                    repair_folder=folder/'review_repair';repair_fit_path=folder/'review_repair_fit.json';p.write(repair_fit_path,fit)
                repair=cpu_call('prepare-repair',repair_folder,case_info=info_path,fit=repair_fit_path,artwork=current_art,direction=direction_path)
                repair_path=Path(repair.get('_cpu_result_path',repair_folder/'repair_preparation.json'))
            job['repair']=repair;job['stages'][stage]={'status':repair.get('status')};save()
            if repair.get('status')!='prepared':break
            stage='stage2_artwork_repair'
            if not cached_repair:
                progress(stage)
                with timing.span('seam_repair',kind='art_stage'):
                    edited=p.repair_art(profile,info,direction,repair,folder/'repair_art')
            repair_used=True;job['repair_art']=edited;job['stages'][stage]={'status':'completed','method':profile['method']};save()
            stage='stage2_refit_and_validation'
            progress(stage)
            fit=cpu_call('finish-repair',folder/'fit_02',case_info=info_path,repair=repair_path,edited_artwork=edited['artwork_path'])
            job['fit']=fit;job['diagnostics']=diagnostics(fit);job['stages'][stage]={'status':'passed' if fit.get('passed') else 'unresolved'}
            current_art=fit.get('artwork_path') or str(folder/'fit_02'/'rescued_artwork.png');save()
            if not fit.get('passed'):break
        job['stages']['conditional_seam_rescue']={'evaluated':True,'called':repair_used,
            'repair_budget_used_by_svg_code_repair':code_repair_used,
            'status':'review_budget_exhausted' if seam_skip_reason else 'completed' if repair_used else 'not_needed' if job['approved'] else 'budget_used_by_svg_code_repair' if code_repair_used else 'no_safe_or_valid_repair'}
        if seam_skip_reason:job['stages']['conditional_seam_rescue'].update(reason=seam_skip_reason,durable_review_dispatches=len(review_ledgers(folder)))
        if not job['final'] and fit and fit.get('final_png_path'):
            select_final(job,fit,current_art)
        if not job['final']:
            stage='diagnostic_export'
            diagnostic=cpu_call('diagnostic-export',folder/'diagnostic',case_info=info_path,artwork=current_art,direction=direction_path,original_position_fallback=True)
            job['diagnostic_export']=diagnostic
            job['final']={'png':diagnostic.get('final_png_path'),'svg':diagnostic.get('final_svg_path')}
            job['approved']=False
        job['latest_fit_diagnostics']=diagnostics(fit) if fit else {}
        if job.get('final_candidate_lineage'):
            job['diagnostics']=job['final_candidate_lineage']['diagnostics']
        # A failed native fit stays unapproved, but its visible diagnostic
        # composite still receives the arm's final editorial assessment.
        if not job.get('review') and job['final'].get('png') and job['final'].get('svg') and len(review_ledgers(folder))>=2:
            job['stages']['final_visual_review']={'status':'not_reviewed_budget_exhausted','reason':'No final-review dispatch remains for this diagnostic candidate.'};save()
        elif not job.get('review') and job['final'].get('png') and job['final'].get('svg'):
            stage='diagnostic_visual_review';progress(stage)
            diagnostic_fit={'final_png_path':job['final']['png'],'final_svg_path':job['final']['svg'],
                'painted_surface_containment':{'passed':False},'diagnostic_only':True}
            last_review=review(profile,info,diagnostic_fit,current_art,folder/('review_02' if repair_used else 'review_01'))
            last_review['scope']='Editorial assessment of an unapproved diagnostic; cannot override CPU failures.'
            job['review']=last_review;job['approved']=False
            job['stages']['final_visual_review']={'status':'diagnostic_only','path':last_review['review_path']};save()
        job['status']='approved' if job['approved'] else 'unapproved_integration'
    except Exception as exc:
        job.update(status='stage_failed',failed_stage=stage,error=p.safe_error(exc),approved=False)
        job['stages'][stage]={'status':'failed','error':p.safe_error(exc)}
        (folder/'failure.log').write_text(p.safe_error(traceback.format_exc()),encoding='utf-8')
        message=p.safe_error(exc).lower()
        if getattr(exc,'status_code',None) in {401,402} or any(x in message for x in ['credit balance','insufficient_quota','insufficient funds','invalid_api_key','authentication_error']):
            with STATE_LOCK:p.write(block,{'profile':profile['id'],'stage':stage,'case':case,'error':p.safe_error(exc),'created_at':now(),'automatic_duplicate_dispatches_prevented':True})
    job['final_hashes']={key:p.sha(path) for key,path in job.get('final',{}).items() if path and Path(path).is_file()}
    job.update(terminal=True,elapsed_seconds=round(time.monotonic()-started,3));save()
    print(json.dumps({'event':'case_finished','profile':profile['id'],'case':case,'status':job['status'],'approved':job['approved'],'failed_stage':job.get('failed_stage')}),flush=True)
    return job

def finish(root,config):
    frozen=p.read(root/'frozen_inputs.json');changed=[name for name,value in frozen.items() if not Path(name).is_file() or p.sha(name)!=value]
    calls=records(root);jobs=[p.read(path) for path in (root/'jobs').glob('*/*/job.json')]
    planned=len(config['cases'])*len(config['profiles'])
    result={'schema':'riskscribe.frozen_multimodel.audit.v1','planned_case_runs':planned,'terminal_cases':sum(j.get('terminal',False) for j in jobs),
        'approved_cases':sum(j.get('approved',False) for j in jobs),'case_failures':sum(j.get('status')=='stage_failed' for j in jobs),
        'complete_all_cases':len(jobs)==planned and all(j.get('terminal') for j in jobs),'all_cases_approved':len(jobs)==planned and all(j.get('approved') for j in jobs),
        'api_calls':sum(r.get('api_calls',r.get('application_dispatches',0)) for r in calls),'api_calls_by_purpose':{},
        'original_sources_and_frozen_code_unchanged':not changed,'changed_frozen_paths':changed,
        'method_note':config['method_note'],'automatic_run':True,'manual_per_case_edits':False,'completed_at':now()}
    for row in calls:
        kind=row.get('purpose',row.get('stage','unknown'));result['api_calls_by_purpose'][kind]=result['api_calls_by_purpose'].get(kind,0)+row.get('api_calls',row.get('application_dispatches',0))
    p.write(root/'final_audit.json',result)
    from reporting import build
    with timing.span('aggregate_reports',kind='reporting'):build(root,contact_sheets=True,package=False)
    p.write(root/'run_status.json',{'status':'complete' if result['complete_all_cases'] else 'partial','audit':result,'updated_at':now()})
    return result

def main():
    global CPU_PROGRAM
    parser=argparse.ArgumentParser();parser.add_argument('--output',default=str(DEFAULT));parser.add_argument('--prepare-only',action='store_true')
    parser.add_argument('--archive',default=str(ARCHIVE))
    parser.add_argument('--allow-api-calls',action='store_true');parser.add_argument('--profiles',nargs='+',choices=list(p.PROFILES),default=list(p.PROFILES))
    parser.add_argument('--cases',nargs='+',choices=CASES);parser.add_argument('--workers',type=int,default=2);parser.add_argument('--finish-only',action='store_true')
    parser.add_argument('--retry-cpu-failures',action='store_true',help='Resume only terminal CPU-stage exceptions; preserve history and reuse saved paid responses.')
    parser.add_argument('--recheck-cpu-revision',action='store_true',help='Revalidate saved artwork after a CPU code correction, preserving all paid responses and repair budget.')
    parser.add_argument('--resume-generated-svg',action='store_true',help='Resume Claude cases with a saved complete code response; one compiler repair uses the conditional repair budget.')
    parser.add_argument('--cpu-script',choices=['cpu.py','cpu_preserve_frozen_lines.py'],default='cpu_preserve_frozen_lines.py')
    parser.add_argument('--retry-frozen-chart-style',action='store_true',help='Re-evaluate only prior frozen-chart style-guard errors with the preserving CPU adapter.')
    args=parser.parse_args()
    timing.configure(args.output,redactor=p.safe_error)
    root,config=prepare(args.output,args.archive)
    CPU_PROGRAM=HERE/args.cpu_script
    if args.retry_frozen_chart_style and CPU_PROGRAM.name=='cpu.py':raise ValueError('Frozen-chart style recovery requires the preserving adapter.')
    if args.prepare_only:print(json.dumps({'status':'prepared','cases':len(CASES),'profiles':len(p.PROFILES),'api_calls':0,'output':str(root)}));return
    if args.finish_only:print(json.dumps(finish(root,config)));return
    if not args.allow_api_calls:raise ValueError('Paid model dispatch requires the explicitly authorized --allow-api-calls run.')
    if not os.getenv('RISKSCRIBE_FROZEN_ROOT'):raise ValueError('Paid runs require the frozen supervised entry point.')
    freeze.assert_frozen(root)
    if args.workers!=4 or p.CPU_WORKERS!=2:raise ValueError('The frozen benchmark requires four workflow workers and two CPU slots.')
    if args.profiles!=list(p.PROFILES) or args.cases is not None:raise ValueError('The frozen controller runs all twenty cases and all three profiles together.')
    if any((args.retry_cpu_failures,args.recheck_cpu_revision,args.resume_generated_svg,args.retry_frozen_chart_style)):
        raise ValueError('Development recovery flags are disabled for the frozen benchmark.')
    # Cooperative restart markers are distinct from real credential/credit
    # circuit breakers. Only this explicitly labelled control marker clears.
    for profile in p.PROFILES:
        block=root/'provider_blocks'/f'{profile}.json'
        if block.is_file() and p.read(block).get('controller_restart')=='cpu_concurrency_2' and p.read(block).get('provider_credentials_problem') is False:
            archive=root/'control_history'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')
            archive.mkdir(parents=True,exist_ok=True);block.rename(archive/block.name)
    lock=root/'.run.lock';fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY);os.write(fd,str(os.getpid()).encode());os.close(fd)
    try:
        invocation=root/'invocations'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')
        invocation.mkdir(parents=True,exist_ok=False)
        p.write(invocation/'manifest.json',{'arguments':vars(args),'code_sha256':{str(path):p.sha(path) for path in HERE.glob('*.py')},'started_at':now()})
        p.write(root/'run_status.json',{'status':'running','cases':args.cases or CASES,'profiles':args.profiles,'cpu_concurrency':p.CPU_WORKERS,'updated_at':now()})
        from reporting import build
        with ThreadPoolExecutor(max_workers=max(1,min(4,args.workers))) as executor:
            pending=[executor.submit(run_case,root,p.PROFILES[profile],case,queue_token=timing.workflow_submitted(profile,case)) for case in (args.cases or CASES) for profile in args.profiles]
            for f in as_completed(pending):
                f.result();build(root,contact_sheets=False,package=False)
        print(json.dumps(finish(root,config)),flush=True)
    finally:lock.unlink(missing_ok=True)

if __name__=='__main__':main()
