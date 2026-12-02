"""Model comparison of the documented Section 6 Route A/B procedure.

Artwork preparation is recorded separately. The decoration controller then
fits prepared art, allows one small seam, or expands before painting. It never
uses the later full-page-retry-then-seam controller or an aesthetic veto.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED
from copy import deepcopy
from datetime import datetime,timezone
import json,os,shutil,subprocess,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
from runtime import HERE,PIPELINE,EXPERIMENTS,SOURCE,modules,historical_policy,BASE_METHOD,load
sys.path.insert(0,str(BASE_METHOD))
import contract
sys.path.insert(0,str(HERE))
_actual=load('_actual_blueprint_providers',HERE/'providers.py')
OriginalBlueprintProviders=_actual.OriginalBlueprintProviders
CompletedArtworkInvalid=_actual.CompletedArtworkInvalid
sys.path.insert(0,str(EXPERIMENTS/'reference_capacity_recovery'))
from cpu_slots import ReentrantCapacityLimiter
sys.path.insert(0,str(HERE))

CASES=tuple(f'case_{i:02d}' for i in range(1,21))
PROFILES=('gpt','claude')
DEFAULT=PIPELINE/'outputs/frozen_multimodel_methodology_actual_blueprint_openai_claude_20261129_v1'
REFERENCE=PIPELINE/'outputs/methodology_model_comparison_preflight_20261129_v1/REFERENCE_REPLAY.json'

def now():return datetime.now(timezone.utc).isoformat()
def emit(value):print(json.dumps(value,ensure_ascii=False),flush=True)
def p():return modules()['p']
def save(path,value):p().write(path,value)

def cpu(action,payload,folder):
    """A bounded child owns each heavy CPU stage; at most two children run."""
    m=modules();m['p'].frozen_check();folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    request={'action':action,'payload':payload,'cpu_source_sha256':p().sha(HERE/'cpu_actions.py'),
             'historical_policy':historical_policy(),'font_floor_relaxation':.15}
    receipt=folder/'request.json';result=folder/'result.json'
    if receipt.is_file() and p().read(receipt)!=request:raise ValueError('Saved CPU request changed.')
    if result.is_file():return p().read(result)
    save(receipt,request);save(folder/'payload.json',payload)
    command=[sys.executable,str(HERE/'cpu_actions.py'),action,'--payload',str(folder/'payload.json'),'--outdir',str(folder)]
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    with m['timing'].resource_slot(p().CPU_LOCK,action,execution_kind='cpu_execution'):
        with (folder/'cpu.log').open('a',encoding='utf-8') as stream:
            process=subprocess.Popen(command,stdout=stream,stderr=subprocess.STDOUT,env=env,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            save(folder/'process.json',{'pid':process.pid,'command':command,'started':now(),'deadline_seconds':600})
            try:code=process.wait(timeout=600)
            except subprocess.TimeoutExpired:
                import psutil
                parent=psutil.Process(process.pid)
                descendants=parent.children(recursive=True)
                for child in reversed(descendants):
                    try:child.terminate()
                    except psutil.NoSuchProcess:pass
                process.terminate();process.wait(timeout=10)
                raise RuntimeError('CPU stage exceeded 600 seconds; no additional model recovery is permitted.')
    if code or not result.is_file():raise RuntimeError('CPU stage failed: '+p().safe_error((folder/'cpu.log').read_text(encoding='utf-8',errors='replace')[-2200:]))
    return p().read(result)

def configuration():
    profiles=[dict(id=k,direction_model=p().PROFILES[k]['reasoning_model'],art_model=p().PROFILES[k]['art_model'],
        art_medium=p().PROFILES[k]['method'],uses_other_profile_artwork=False) for k in PROFILES]
    prep=dict(basis='historical_preparation_control',maximum_full_page_candidates=2,conditional_second_candidate=True,
        guide_kind='full_informative_structural_blueprint',resolution_rule='original_generalized_image_size_1327104_pixels',
        selection_rule='fewest_unresolved_then_OCR_clean_then_target_area_then_attempt',
        preparation_is_separate_from_route_a_seam_budget=True,
        per_case_grounded_theme_prepared_for_all_inputs=True,
        initial_route_B_does_not_generate_unused_Route_A_paintings=True,
        route_B_generation_guide='actual_expanded_native_infographic_with_text_and_charts',
        scene_generation_output='artwork_only_zero_text_zero_chart_marks',
        abstract_text_free_proxies_used=False)
    cfg=contract.comparison_setup(preparation=prep,profiles=profiles)
    cfg.update(cases=list(CASES),source_run=str(SOURCE),source_archive=str(PIPELINE.parent/'20_cases_without_labels.zip'),
        source_archive_sha256=p().sha(PIPELINE.parent/'20_cases_without_labels.zip'),
        historical_native_policy=historical_policy(),text_palette_headroom=[6.,9.,15.],quantitative_palette_headroom=3.3,
        CPU_deadline_seconds=600,CPU_workers=2,workflow_workers=4,transport_retries=0,
        known_good_CPU_replay_required=True,gemini_enabled=False,no_manual_per_case_rules=True)
    return cfg

def prepare(root):
    m=modules();contract.verify_authority();m['freeze'].assert_frozen(SOURCE)
    reference=p().read(REFERENCE)
    if not (reference.get('passed') and reference.get('rendered_rgba_identical_to_preferred')
            and reference.get('rendered_different_pixels')==0 and reference.get('model_calls')==0):
        raise ValueError('The exact historical CPU reference replay must pass before a comparison.')
    root=Path(root).resolve()
    if not root.is_relative_to((PIPELINE/'outputs').resolve()) or not root.name.startswith('frozen_multimodel_methodology_'):
        raise ValueError('Use a separate frozen_multimodel_methodology_* output.')
    root.mkdir(parents=True,exist_ok=True)
    cfg=configuration()
    if (root/'protocol.json').is_file():
        if p().read(root/'protocol.json')!=cfg:raise ValueError('An existing comparison configuration cannot change.')
    else:save(root/'protocol.json',cfg)
    for case in CASES:
        source=SOURCE/'inputs'/case/'case_info.json';info=p().read(source)
        cache=info['original_cache'];assert p().sha(cache['source_svg'])==cache['source_svg_sha256']
        target=root/'inputs'/case/'case_info.json';target.parent.mkdir(parents=True,exist_ok=True)
        if target.is_file():assert target.read_bytes()==source.read_bytes()
        else:shutil.copyfile(source,target)
        prepared=cpu('prepare',{'cache':cache},root/'prepared_inputs'/case)
        assert prepared['route']['route']==info['route']
        emit(dict(event='input_prepared',case=case,route=info['route'],model_calls=0))
        preview=root/'originals'/(case+'.png');preview.parent.mkdir(exist_ok=True)
        if not preview.is_file():shutil.copyfile(prepared['blueprint'],preview)
    identity={str(path.resolve()):p().sha(path) for path in (root/'inputs').glob('*/case_info.json')}
    save(root/'prepared_input_hashes.json',identity)
    save(root/'PREPARATION.json',dict(prepared=True,cases=20,profiles=list(PROFILES),model_calls=0,
        historical_reference_pixel_identical=True,methodology_document_unchanged=True))
    return cfg

def adapter():
    m=modules()
    return OriginalBlueprintProviders(p(),m['earlier'],m['earlier_image'],m['spread'],m['prompting'])

def cache_for(root,profile,case):
    cache=deepcopy(p().read(root/'inputs'/case/'case_info.json')['original_cache'])
    direction=root/'jobs'/profile/case/'direction/art_direction.json'
    if direction.is_file():cache.update(art_direction_path=str(direction),art_direction_sha256=p().sha(direction))
    return cache

def ledger_counts(folder):
    counts=dict(direction_a=0,direction_b_shared_allocation=0,prepared_full_pages=0,spread_generation=0,masked_edit=0,vlm=0)
    for path in folder.glob('**/ledger.json'):
        relative=path.relative_to(folder).parts;n=p().read(path).get('application_dispatches',0)
        if relative[0]=='direction':counts['direction_a']+=n
        elif relative[0].startswith('prepared_'):counts['prepared_full_pages']+=n
        elif relative[0]=='spread':counts['spread_generation']+=n
        elif relative[0]=='seam':counts['masked_edit']+=n
    for path in folder.glob('seam/**/masked_image_calls.json'):
        counts['masked_edit']+=sum(r.get('application_image_calls',1) for r in p().read(path))
    if not (counts['direction_a']<=1 and counts['prepared_full_pages']<=2 and counts['spread_generation']<=1 and counts['masked_edit']<=1):
        raise ValueError('Per-case dispatch budget exceeded.')
    return counts

def verified_terminal(folder):
    path=Path(folder)/'job.json'
    if not path.is_file():return None
    job=p().read(path)
    if not job.get('terminal'):return None
    if set(job.get('final_hashes',{}))!={'png','svg'}:raise ValueError('A completed job lacks exact native export bindings.')
    for kind,digest in job['final_hashes'].items():
        value=job.get('final',{}).get(kind)
        if not value or not Path(value).is_file() or p().sha(value)!=digest:
            raise ValueError('A completed native export changed; preserve the output and do not redispatch.')
    return job

def publish(root,job,result,cache,*,warning=None):
    folder=root/'jobs'/job['profile_id']/job['case_id'];final=result['final'] if 'final' in result else result
    for kind in ('png','svg'):
        target=folder/('final_infographic.'+kind);source=Path(final['final_'+kind+'_path'])
        if target.resolve()!=source.resolve():shutil.copyfile(source,target)
        job.setdefault('final',{})[kind]=str(target)
    if warning:job['warnings'].append(warning)
    job.update(terminal=True,status='stage_failed' if job.get('error') else 'exported',diagnostics=final.get('diagnostics',{}),
        artwork_path=final.get('artwork_path') or job.get('artwork_path'),api_calls=ledger_counts(folder),
        finished_at_utc=now(),canonical_source_unchanged=p().sha(cache['source_svg'])==cache['source_svg_sha256'])
    checks=job['execution_contract'];checks['native_content_policy_locked']=True
    job['final_preservation_measured_pass']=job['diagnostics'].get('canonical',{}).get('passed')
    checks['seam_dispatches']=job['api_calls']['masked_edit']
    checks['route_b_full_spread_dispatches']=job['api_calls']['spread_generation']
    checks['final_route']='B' if job['route']=='expanded_editorial_spread' else 'A'
    checks['route_b_translation_only']=True
    job['method_contract_validation']=contract.validate_execution(checks)
    job['method_contract_passed']=True
    job['method_contract_validation_scope']='Dispatch and transformation policy; final preservation, geometry and contrast are measured separately as passive diagnostics.'
    job['final_hashes']={kind:p().sha(value) for kind,value in job['final'].items()}
    save(folder/'job.json',job);emit(dict(event='case_finished',profile=job['profile_id'],case=job['case_id'],route=job['route']))
    return job

def paper_fallback(root,job,error):
    from PIL import Image
    folder=root/'jobs'/job['profile_id']/job['case_id'];folder.mkdir(parents=True,exist_ok=True)
    cache=cache_for(root,job['profile_id'],job['case_id']);m=modules()
    direction_path=Path(cache['art_direction_path']);direction=p().read(direction_path)
    if not direction.get('palette'):direction={'palette':{'paper_hex':'#F6F2E9'}}
    info=p().read(root/'prepared_inputs'/job['case_id']/'result.json')
    # An infrastructure/provider failure is an explicitly labelled native
    # fallback, never an extra generation or an invented approval.
    plan=job.get('spread_plan')
    size=(plan['width'],plan['height']) if plan else tuple(info['native_canvas'])
    existing=Path(job['artwork_path']) if job.get('artwork_path') else None
    retained=False
    if existing and existing.is_file():
        with Image.open(existing) as image:retained=image.size==size
    if retained:painting=existing
    else:
        painting=folder/'native_paper_fallback.png'
        Image.new('RGB',size,direction['palette'].get('paper_hex','#F6F2E9')).save(painting)
    result=cpu('compose_b' if plan else 'fallback_a',dict(cache=cache,plan=plan,direction=direction,
        artwork_path=str(painting)),folder/'failure_export')
    job.update(error=p().safe_error(error),native_paper_fallback=not retained,retained_artwork_cpu_fallback=retained,artwork_path=str(painting))
    return publish(root,job,result,cache,warning=dict(code='retained_artwork_cpu_fallback' if retained else 'native_paper_fallback',message=p().safe_error(error)))

def initial_job(root,profile,case):
    info=p().read(root/'inputs'/case/'case_info.json')
    return dict(profile_id=profile,case_id=case,terminal=False,status='preparing',initial_route=info['route'],route=info['route'],
        warnings=[],final={},source_svg_sha256=info['original_source_svg_sha256'],artistic_approval_claimed=False,
        execution_contract=dict(diagnostics_passive=True,always_export_native_content=True,native_content_policy_locked=True,
            blocking_vlm_reviews=0,seam_dispatches=0,full_page_dispatches_after_seam=0,route_a_postfit_full_page_retries=0,
            route_b_full_spread_dispatches=0,route_b_full_page_retries=0))

def phase_a(root,identity,case):
    folder=root/'jobs'/identity/case;folder.mkdir(parents=True,exist_ok=True)
    saved=verified_terminal(folder)
    if saved:return saved
    job=initial_job(root,identity,case);profile=p().PROFILES[identity];a=adapter()
    emit(dict(event='case_started',profile=identity,case=case,initial_route=job['initial_route']))
    try:
        prepared=p().read(root/'prepared_inputs'/case/'result.json')
        direction=a.direction_a(profile,prepared['context'],folder/'direction',allow_paid=True)
        cache=cache_for(root,identity,case)
        if job['initial_route']=='immersive_in_place':
            candidates=[];feedback=None
            for attempt in (1,2):
                prompt=modules()['earlier'].compile_prompt(direction['direction'],prepared['context'],fit_failure=feedback)
                try:art=a.generate_prepared_page(profile,prepared['blueprint'],prompt,prepared['native_canvas'],
                    folder/f'prepared_{attempt:02d}',attempt=attempt,allow_paid=True,direction=direction['direction'])
                except CompletedArtworkInvalid as exc:
                    feedback={'reason':'Completed invalid static illustration: '+p().safe_error(exc)}
                    job['warnings'].append(dict(code='completed_invalid_preparation',attempt=attempt,message=p().safe_error(exc)))
                    continue
                artwork=dict(attempt=attempt,path=art['artwork_path'],sha256=art['artwork_sha256'])
                candidate=cpu('fit',dict(cache=cache,artwork=artwork),folder/f'fit_{attempt:02d}')
                candidates.append(candidate);feedback=candidate['row']['native_fit']
                job.update(candidates=candidates,artwork_path=artwork['path'])
                if candidate['unresolved_component_count']==0:break
            if not candidates:raise ValueError('Neither prepared illustration met its static contract.')
            selected=min(candidates,key=lambda r:(r['unresolved_component_count'],not r['ocr_clean'],r['target_pixel_union_area'],r['artwork']['attempt']))
            job.update(selected=selected,candidates=candidates,artwork_path=selected['artwork']['path'])
            planned=cpu('plan_a',dict(cache=cache,selected=selected),folder/'route_a')
            if planned['status']=='native_pass':return publish(root,job,planned,cache)
            if planned['status']=='seam_prepared':
                job['execution_contract'].update(seam_dispatches=1,raw_unresolved_at_seam=selected['unresolved_component_count'],
                    joint_unresolved_at_seam=len(planned['rescue']['unresolved']))
                contract.validate_execution(job['execution_contract'])
                edited=a.repair(profile,dict(cache=cache,native_canvas=prepared['native_canvas']),direction['direction'],
                    {'preparation':planned['preparation']},folder/'seam',allow_paid=True)
                result=cpu('finish_a',dict(cache=cache,selected=selected,prepared=planned,edited=edited),folder/'after_seam')
                return publish(root,job,result,cache)
            job.update(route='expanded_editorial_spread',route_reason=planned.get('reason'))
        spread=cpu('prepare_b',{'cache':cache},folder/'route_b')
        job.update(status='waiting_for_shared_brief',spread_plan=spread['plan'],spread_context=spread['context'],
            native_preflight=spread['preflight'],api_calls=ledger_counts(folder))
        save(folder/'pending_b.json',job);return job
    except Exception as exc:
        if isinstance(exc,modules()['freeze'].FreezeMismatch):raise
        return paper_fallback(root,job,exc)

def phase_b(root,identity,case,brief,shared):
    folder=root/'jobs'/identity/case
    saved=verified_terminal(folder)
    if saved:return saved
    job=p().read(folder/'pending_b.json');cache=cache_for(root,identity,case)
    try:
        plan=job['spread_plan'];profile=p().PROFILES[identity]
        prompt=modules()['prompting'].build_prompt(cache,plan,brief)
        art=adapter().generate_spread(profile,plan['blueprint']['path'],prompt,[plan['width'],plan['height']],folder/'spread',allow_paid=True,info=dict(cache=cache,plan=plan,guide_path=plan['blueprint']['path'],native_canvas=[plan['width'],plan['height']]),direction=brief)
        job['execution_contract']['route_b_full_spread_dispatches']=1
        job.update(artwork_path=art['artwork_path'],shared_direction=shared,art_direction=brief)
        result=cpu('compose_b',dict(cache=cache,plan=plan,direction=brief,artwork_path=art['artwork_path']),folder/'composition')
        result=publish(root,job,result,cache)
        result['api_calls']['direction_b_shared_allocation']=1/max(1,shared['served_cases'])
        save(folder/'job.json',result);return result
    except Exception as exc:
        if isinstance(exc,modules()['freeze'].FreezeMismatch):raise
        return paper_fallback(root,job,exc)

def pool_phase(root,tasks,state,phase):
    import reporting
    state.update(phase=phase,updated_at=now());save(root/'BATCH_STATUS.json',state)
    results=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures={pool.submit(function,*args):args for function,args in tasks}
        while futures:
            done,_=wait(futures,timeout=20,return_when=FIRST_COMPLETED)
            for future in done:
                futures.pop(future);results.append(future.result())
            terminal=list((root/'jobs').glob('*/*/job.json'))
            state.update(completed_jobs=len(terminal),updated_at=now())
            save(root/'BATCH_STATUS.json',state)
            emit(dict(event='heartbeat',phase=phase,completed_jobs=len(terminal),remaining_phase_tasks=len(futures)))
            if done:reporting.build(root,complete=False)
    return results

def execute(args):
    root=Path(args.output).resolve();m=modules();p().CPU_LOCK=ReentrantCapacityLimiter(2)
    cfg=prepare(root)
    import reporting
    reporting.build(root,complete=False)
    if not args.allow_api_calls:
        emit(dict(status='prepared_no_api_calls',output=str(root),cases=20,workflows=40));return 0
    tests=root/'OFFLINE_TESTS.json'
    if not tests.is_file() or not p().read(tests).get('passed'):raise ValueError('Passing offline regression evidence is required before model dispatch.')
    lock=root/'.controller.lock'
    if lock.exists():raise ValueError('Another controller is registered; never run a second copy.')
    import benchmark
    specs=benchmark.source_specs(PIPELINE.parent/'20_cases_without_labels.zip')
    specs.extend([{'path':HERE,'patterns':['*.py','*.md'],'recursive':False},
        {'path':BASE_METHOD,'patterns':['*.py','*.md'],'recursive':False},
        {'path':EXPERIMENTS/'methodology_cached_comparison','patterns':['*.py','*.md'],'recursive':False},
        root/'protocol.json',root/'OFFLINE_TESTS.json',REFERENCE,contract.DOCUMENT,
        root/'prepared_input_hashes.json',{'path':root/'prepared_inputs','patterns':['result.json','informative_blueprint.png'],'recursive':True},
        {'path':SOURCE/'source_packets','patterns':['*.json','*.svg','*.png','*.zip'],'recursive':True},
        {'path':root/'inputs','patterns':['case_info.json'],'recursive':True},
        EXPERIMENTS/'reference_capacity_recovery/cpu_slots.py'])
    manifest=m['freeze'].create_manifest(root,specs,cfg)
    os.environ.update(RISKSCRIBE_FROZEN_ROOT=str(root),RISKSCRIBE_EXPECTED_FREEZE_SHA=manifest['manifest_sha256'],
        RISKSCRIBE_EXPECTED_PREPARED_SHA=p().sha(root/'prepared_input_hashes.json'),PYTHONDONTWRITEBYTECODE='1')
    for identity in PROFILES:p().credential(p().PROFILES[identity])
    fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY);os.write(fd,str(os.getpid()).encode());os.close(fd)
    state=dict(status='running',planned_jobs=40,completed_jobs=0,started_at_utc=now(),gemini_enabled=False,
        method='Section6_RouteA_B',historical_reference_pixel_identical=True)
    m['timing'].configure(root,redactor=p().safe_error)
    try:
        prepared=pool_phase(root,[(phase_a,(root,profile,case)) for case in CASES for profile in PROFILES],state,'prepared_artwork_and_route_A')
        tasks=[]
        for identity in PROFILES:
            cohort=[j for j in prepared if not j.get('terminal') and j['profile_id']==identity]
            if not cohort:continue
            shared=adapter().direction_b_batch(p().PROFILES[identity],[j['spread_context'] for j in cohort],root/'theme'/identity,allow_paid=True)
            metadata=dict(path=str(root/'theme'/identity),served_cases=len(cohort),physical_calls=shared.get('model_calls',0))
            for job in cohort:tasks.append((phase_b,(root,identity,job['case_id'],shared['briefs'][job['case_id']],metadata)))
        pool_phase(root,tasks,state,'expanded_route_B')
        outcomes=[p().read(root/'jobs'/profile/case/'job.json') for profile in PROFILES for case in CASES]
        freeze_check=m['freeze'].verify_frozen(root)
        original=m['freeze'].verify_frozen(SOURCE)
        checks=[{'profile_id':j['profile_id'],'case_id':j['case_id'],'checks':contract.validate_execution(j['execution_contract']),
            'final_hashes_exact':all(p().sha(j['final'][k])==v for k,v in j['final_hashes'].items())} for j in outcomes]
        audit=dict(all40_terminal=len(outcomes)==40 and all(j.get('terminal') for j in outcomes),records=checks,
            freeze=freeze_check,source_freeze=original,methodology_authority=contract.verify_authority(),
            model_calls_during_audit=0,artistic_approval_claimed=False,diagnostics_passive=True,
            passed=all(r['final_hashes_exact'] for r in checks) and freeze_check['passed'] and original['passed'])
        save(root/'final_audit.json',audit);reporting.build(root,complete=True)
        state.update(status='complete' if audit['passed'] else 'audit_failed',completed_jobs=40,final_audit_passed=audit['passed'])
    except Exception as exc:
        state.update(status='failed',error=p().safe_error(exc));raise
    finally:
        state.update(finished_at_utc=now(),updated_at=now());save(root/'BATCH_STATUS.json',state)
        lock.unlink(missing_ok=True)
    return 0 if state['status']=='complete' else 1

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',default=str(DEFAULT))
    parser.add_argument('--allow-api-calls',action='store_true');args=parser.parse_args()
    return execute(args)

if __name__=='__main__':raise SystemExit(main())
