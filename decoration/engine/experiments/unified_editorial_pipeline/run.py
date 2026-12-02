"""Automatic geometry routing, bounded image execution and passive native audit."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
os.environ['PYTHONDONTWRITEBYTECODE']='1'
sys.dont_write_bytecode=True
from common import CASES,PIPELINE,source_cache,read,write,sha,digest,now,preserve_inputs,verify_preservation
from router import ROUTE_A,ROUTE_B

DEFAULT_SOURCE=PIPELINE/'outputs/automatic_20_cases_20261125_run03'
DEFAULT_APPROVED=PIPELINE/'outputs/automatic_20_cases_20261126_run06'
DEFAULT_OUTPUT=PIPELINE/'outputs/unified_20_cases_final_v1'

def plain(value):
    import numpy as np
    if isinstance(value,np.ndarray):return None
    if isinstance(value,np.generic):return value.item()
    if isinstance(value,Path):return str(value.resolve())
    if isinstance(value,dict):return {str(k):plain(v) for k,v in value.items() if not isinstance(v,np.ndarray) and not callable(v)}
    if isinstance(value,(list,tuple)):return [plain(v) for v in value]
    return value

def allowed_output(output,source,approved):
    output=Path(output).resolve()
    protected=[Path(source).resolve(),Path(approved).resolve(),PIPELINE/'outputs/editorial_spread_pilot_v1',
               PIPELINE/'outputs/nonblocking_20_cases_cpu_v1']
    if not output.is_relative_to(PIPELINE.parent) or any(output.is_relative_to(p.resolve()) for p in protected):
        raise ValueError('New outputs must remain in the workspace and outside every prior run.')
    return output

def frozen_routing(source,root):
    from router import build_routing_plan,inspect_prepared
    path=root/'routing_plan.json'
    if not path.exists():return build_routing_plan(source,root,CASES)
    result=read(path)
    if [r['case_id'] for r in result['cases']]!=list(CASES):raise ValueError('Routing cohort changed.')
    for row in result['cases']:
        measured=inspect_prepared(Path(source)/'cases'/row['case_id']/'prepared',row['case_id'])
        for key in ('route','occupied_ratio','largest_open_window_ratio','chart_count','aspect_ratio','layout_sha256','canonical_manifest_sha256'):
            if row[key]!=measured[key]:raise ValueError('Saved pre-generation routing no longer matches canonical geometry.')
    return result

def prepare_case(source,approved,root,identity):
    from reuse import verify_approved_origin
    from layout import plan_spread
    import native
    import route_a
    cache=source_cache(source,identity);folder=root/'cases'/identity;folder.mkdir(parents=True,exist_ok=True)
    routing=next(r for r in read(root/'routing_plan.json')['cases'] if r['case_id']==identity)
    plan_path=folder/'layout_plan.json';execution_path=folder/'execution_plan.json'
    original=folder/'original_layout.png'
    if not original.exists():native.render_original(cache,original)
    if execution_path.exists():
        execution=read(execution_path)
        if execution['source_svg_sha256']!=cache['source_svg_sha256']:raise ValueError('Prepared execution source changed.')
        # A provenance lookup can become available before dispatch (for
        # example, after an offline archive mount). Prefer exact approval
        # over spending a seam edit; never revise an already dispatched job.
        if execution['initial_route']==ROUTE_A and execution['method']!='approved_exact_reuse' and not (folder/'route_a/masked_dispatch.json').exists() and not (folder/'artwork/generation/image_calls.json').exists():
            try:
                origin=verify_approved_origin(approved,identity,cache,source_snapshot=root/'approved_runtime_snapshot')
            except Exception:pass
            else:
                write(folder/'pre_reuse_execution_plan.json',execution)
                execution.update(method='approved_exact_reuse',route=ROUTE_A,approved_origin=origin,route_reason=routing['route_reason'])
                execution.pop('approved_reuse_unavailable',None)
                write(execution_path,execution);write(plan_path,route_a.inplace_plan(cache))
        return cache,folder,read(plan_path),execution
    execution=dict(case_id=identity,initial_route=routing['route'],route=routing['route'],route_reason=routing['route_reason'],
        source_svg_sha256=cache['source_svg_sha256'],new_api_calls_before_preparation=0)
    if routing['route']==ROUTE_A:
        try:
            origin=verify_approved_origin(approved,identity,cache,source_snapshot=root/'approved_runtime_snapshot')
            execution.update(method='approved_exact_reuse',approved_origin=origin)
        except Exception as error:
            from image_backend import safe_error
            diagnostic=route_a.evaluate_cached(cache,folder/'route_a',source,diagnostic_roots=[approved])
            execution.update(method=diagnostic['decision'],approved_reuse_unavailable=safe_error(error),
                             diagnostic_path=str(folder/'route_a/route_a_cpu.json'))
            if diagnostic['unresolved_component_count']>=3:
                execution.update(route=ROUTE_B,route_reason='route_a_escalated_before_image_three_or_more_components')
    if execution['route']==ROUTE_B:
        plan=plan_spread(cache,folder/'layout')
        from art_direction import context_for,fallback_briefs
        context=context_for(cache,plan);write(folder/'art_direction_context.json',context)
        placeholder=fallback_briefs([context],'CPU preflight only, before the shared model brief.')[identity]
        preflight=native.prepare_foreground(cache,plan,placeholder,folder/'native_preflight')
        write(folder/'native_preflight/preflight_receipt.json',plain(preflight))
        execution.update(method='single_full_spread_generation',native_preflight_passed=preflight['diagnostics']['canonical'].get('passed'))
    else:plan=route_a.inplace_plan(cache)
    write(plan_path,plan);write(execution_path,execution)
    return cache,folder,plan,execution

def _completed(folder):
    path=folder/'manifest.json'
    if not path.exists():return None
    manifest=read(path)
    if not all((folder/name).is_file() and sha(folder/name)==h for name,h in manifest['files'].items()):
        raise ValueError('A completed export differs from its manifest; preserve it for inspection.')
    return read(folder/'report.json')

def _publish(result,folder):
    for key,name in (('final_png_path','final_infographic.png'),('final_svg_path','final_infographic.svg')):
        source=Path(result[key]);target=folder/name
        if source.resolve()!=target.resolve():shutil.copyfile(source,target)
        if sha(source)!=sha(target):raise ValueError('Published final differs from the validated bytes.')

def _report(cache,folder,plan,execution,result,**extra):
    _publish(result,folder)
    report=dict(schema='riskscribe.unified.editorial_case.v1',case_id=cache['case_id'],status='exported',exported=True,
        generated_at=now(),initial_route=execution['initial_route'],route=execution['route'],route_reason=execution['route_reason'],
        scenic_placement=plan['stage_mode'],source_svg_sha256=cache['source_svg_sha256'],source_input_sha256=cache['input_sha256'],
        original_canvas=[plan['original_width'],plan['original_height']],final_canvas=[plan['width'],plan['height']],
        scenic_fraction=plan['scenic_fraction'],layout=plan,layout_diagnostics=plan['diagnostics'],
        paths=dict(original_layout=str(folder/'original_layout.png'),final_png=str(folder/'final_infographic.png'),final_svg=str(folder/'final_infographic.svg')),
        diagnostics=plain(result['diagnostics']),native_composition=plain(result),
        warnings=result.get('warnings',[]),published_bytes_match_validated=True,manual_per_case_edits=False,
        native_facts_from_llm=False,canonical_native_content_locked=True,new_glyph_scaling_used=False,
        historical_native_scaling=result.get('historical_native_scaling'),
        diagnostics_are_passive=True,export_veto=False,blocking_vlm_vetoes=0,artistic_approval_claimed=False,
        composition_runtime_sha256=sha(HERE/'native.py'),**extra)
    write(folder/'report.json',plain(report))
    write(folder/'manifest.json',dict(schema='riskscribe.unified.case_exports.v1',files={name:sha(folder/name) for name in ('final_infographic.png','final_infographic.svg','report.json')}))
    return report

def _emergency_native(cache,plan,folder,error):
    """Retain exact native packet even if the renderer/diagnostic backend fails."""
    import native
    direction_path=folder.parent/'art_direction.json'
    return native.emergency_export(cache,plan,folder,art_direction=read(direction_path) if direction_path.exists() else None,error=error)

def case_job(source,approved,root,identity,*,phase='prepare',allow_paid=False):
    from image_backend import generate_spread,safe_error
    import native
    cache,folder,plan,execution=prepare_case(source,approved,root,identity)
    if phase=='prepare':return execution
    complete=_completed(folder)
    if complete:return complete
    if execution['method']=='approved_exact_reuse':
        from reuse import import_approved_export
        result=import_approved_export(approved,identity,cache,output_case=folder,source_snapshot=root/'approved_runtime_snapshot',revalidate=True)
        return _report(cache,folder,plan,execution,result,editorial_medium='approved historical watercolor',
            reuse=result['approved_origin'],provenance=dict(exact_approved_export_reused=True,origin_run=str(approved),current_api_calls=0),
            api_calls=dict(art_direction=0,image_generation=0,masked_edit=0,vlm=0),api_ledgers={})
    if execution['route']==ROUTE_A:
        from route_a import execute
        from masked_backend import masked_edit_callback
        outcome=execute(cache,folder/'route_a',read(execution['diagnostic_path']),masked_edit_callback,native.compose)
        if outcome.get('status')=='escalate_to_route_b':
            # Joint target escalation happens before a single image dispatch.
            from layout import plan_spread
            from art_direction import context_for
            plan=plan_spread(cache,folder/'layout');write(folder/'layout_plan.json',plan)
            write(folder/'art_direction_context.json',context_for(cache,plan))
            execution.update(route=ROUTE_B,method='single_full_spread_generation',route_reason=outcome['reason'])
            write(folder/'execution_plan.json',execution)
            return dict(case_id=identity,status='new_route_b_requires_shared_brief',api_calls=0)
        return _report(cache,folder,plan,execution,outcome['final'],editorial_medium='cached watercolor with optional surgical seam',
            route_a_execution=outcome,api_calls=dict(art_direction=0,image_generation=0,masked_edit=outcome['api_calls'],vlm=0),
            api_ledgers=dict(masked_edit='route_a/seam/edit/seam_edit_calls.json'))
    if phase!='execute_b':return dict(case_id=identity,status='waiting_for_shared_brief')
    direction=read(folder/'art_direction.json');shared=read(root/'theme/art_direction_calls.json')[0]
    generation_folder=folder/'artwork/generation';generation_error=None
    try:
        generation=generate_spread(identity,generation_folder,plan['blueprint']['path'],folder/'image_prompt.txt',
            (plan['width'],plan['height']),allow_paid=allow_paid)
        if generation.get('status')!='completed':return dict(case_id=identity,status='prepared_no_api_call')
        artwork=Path(generation['artwork_path'])
    except Exception as error:
        from PIL import Image
        generation_error=dict(error_type=type(error).__name__,error=safe_error(error))
        generation=read(generation_folder/'image_calls.json')[0] if (generation_folder/'image_calls.json').exists() else dict(status='not_dispatched')
        artwork=folder/'generation_failure_paper.png'
        Image.new('RGB',(plan['width'],plan['height']),direction['palette']['paper_hex']).save(artwork)
    composition=folder/'native'
    try:result=native.compose(cache,plan,artwork,composition,direction)
    except Exception as error:result=_emergency_native(cache,plan,folder/'emergency_native',error)
    return _report(cache,folder,plan,execution,result,editorial_medium=direction['editorial_medium'],art_direction=direction,
        image_generation=generation,generation_error=generation_error,
        api_calls=dict(art_direction=0,image_generation=int((generation_folder/'image_calls.json').exists()),masked_edit=0,vlm=0),
        api_ledgers=dict(image_generation='artwork/generation/image_calls.json'),
        shared_art_direction=dict(request_fingerprint=shared['request_fingerprint'],ledger_path='theme/art_direction_calls.json',
            participants=len(shared['served_case_ids']),total_batch_calls=1))

def workers(source,approved,root,identities,phase,allow_paid=False,max_workers=3):
    def one(identity):
        folder=root/'cases'/identity;folder.mkdir(parents=True,exist_ok=True)
        command=[sys.executable,str(HERE/'run.py'),'--source-run',str(source),'--approved-run',str(approved),'--output',str(root),
                 '--case',identity,'--phase',phase]
        if allow_paid:command.append('--allow-api-calls')
        environment=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
        with (folder/'execution.log').open('a',encoding='utf-8') as stream:
            completed=subprocess.run(command,stdout=stream,stderr=subprocess.STDOUT,env=environment)
        result=dict(case_id=identity,phase=phase,exit_code=completed.returncode)
        print(json.dumps(result),flush=True);return result
    with ThreadPoolExecutor(max_workers=max_workers) as pool:return [job.result() for job in as_completed([pool.submit(one,k) for k in identities])]

def finish(root,source,approved,snapshot,worker_results):
    # Explicit import by path prevents legacy helper imports from shadowing it.
    spec=importlib.util.spec_from_file_location('_unified_current_reporting',HERE/'reporting.py')
    reporting=importlib.util.module_from_spec(spec);spec.loader.exec_module(reporting)
    historical=reporting.historical_inventory(source,approved)
    summary=reporting.generate(root,historical=historical)
    preservation=verify_preservation(snapshot)
    images={k:read(root/'cases'/k/'artwork/generation/image_calls.json') if (root/'cases'/k/'artwork/generation/image_calls.json').exists() else [] for k in CASES}
    briefs=read(root/'theme/art_direction_calls.json') if (root/'theme/art_direction_calls.json').exists() else []
    routing=read(root/'routing_plan.json')
    rates=summary['diagnostic_pass_rates']
    all_validated=all(rates[key]['passed_case_count']==len(CASES) for key in ('canonical','chromium_geometry','wcag'))
    reports=[read(root/'cases'/k/'report.json') for k in CASES if (root/'cases'/k/'report.json').exists()]
    audit=dict(schema='riskscribe.unified.final_audit.v1',created_at=now(),all_twenty_exported=summary['all_cases_exported'],
        all_twenty_validated=all_validated,validation_is_not_aesthetic_approval=True,expected_cases=list(CASES),
        route_distribution=summary['route_distribution'],scenic_distribution=summary['scenic_placement_distribution'],
        editorial_medium_distribution=summary['editorial_medium_distribution'],new_api_calls=summary['new_api_calls'],
        historical_api_usage=historical,diagnostic_pass_rates=rates,prior_preservation=preservation,
        workers=worker_results,per_case_image_jobs={k:len(v) for k,v in images.items()},shared_brief_calls=len(briefs),
        image_budget_passed=all(len(v)<=1 for v in images.values()) and len(briefs)<=1,
        successful_full_spread_jobs=sum(r.get('status')=='completed' for v in images.values() for r in v),
        generated_artwork_fallbacks=[r['case_id'] for r in reports if r.get('generation_error')],
        art_direction_cpu_fallback_cases=[r['case_id'] for r in reports if r.get('art_direction',{}).get('grounded_cpu_fallback')],
        shared_art_direction_audit=briefs[0] if briefs else None,
        exact_reused_exports=[r['case_id'] for r in reports if r.get('reuse')],
        router_saved_before_paid_calls=routing['created_before_image_generation'],router_all_under_one_second=routing['all_cases_under_one_second'],
        maximum_routing_seconds=max(r['elapsed_seconds'] for r in routing['cases']),
        canonical_wording_numbers_glyphs_from_llm=False,manual_per_case_edits=False,
        blocking_vlm_reviews=0,transport_max_retries=0,passive_diagnostics=True,export_withholding_enabled=False)
    write(root/'final_audit.json',audit)
    reporting.generate(root,historical=historical)
    print(json.dumps(dict(exported=summary['exported_case_count'],all_validated=all_validated,new_api_calls=summary['new_api_calls'],prior_unchanged=preservation['passed'])),flush=True)
    return 0 if summary['all_cases_exported'] and preservation['passed'] else 2

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-run',type=Path,default=DEFAULT_SOURCE)
    parser.add_argument('--approved-run',type=Path,default=DEFAULT_APPROVED)
    parser.add_argument('--output',type=Path,default=DEFAULT_OUTPUT)
    parser.add_argument('--case',choices=CASES)
    parser.add_argument('--phase',choices=['prepare','execute_a','execute_b'],default='prepare')
    parser.add_argument('--prepare-only',action='store_true')
    parser.add_argument('--allow-api-calls',action='store_true')
    parser.add_argument('--finish-only',action='store_true')
    parser.add_argument('--resume-cpu-recovery',action='store_true',help='Archive the previous unified runtime and recover saved art direction without repeating any model call.')
    parser.add_argument('--workers',type=int,choices=(1,2,3),default=3)
    args=parser.parse_args();source=args.source_run.resolve();approved=args.approved_run.resolve()
    root=allowed_output(args.output,source,approved);root.mkdir(parents=True,exist_ok=True)
    if args.case:
        if args.allow_api_calls:
            frozen=root/'experiment.json'
            if not frozen.is_file():raise ValueError('Run the batch controller before a paid worker so routing and runtime are frozen first.')
            if not all(Path(p).is_file() and sha(p)==h for p,h in read(frozen)['runtime'].items()):raise ValueError('A paid worker runtime differs from its frozen controller; no API call was made.')
        result=case_job(source,approved,root,args.case,phase=args.phase,allow_paid=args.allow_api_calls)
        print(json.dumps(dict(case_id=args.case,status=result.get('status',result.get('method')))),flush=True);return 0
    snapshot=preserve_inputs(root,[source,approved,PIPELINE/'outputs/editorial_spread_pilot_v1',PIPELINE/'outputs/nonblocking_20_cases_cpu_v1'])
    frozen_routing(source,root)
    from reuse import prepare_runtime_snapshot
    prepare_runtime_snapshot(approved,root/'approved_runtime_snapshot')
    if args.finish_only:return finish(root,source,approved,snapshot,[])
    results=workers(source,approved,root,CASES,'prepare',max_workers=args.workers)
    if any(r['exit_code'] for r in results):
        write(root/'PREPARATION.json',dict(cases=results,api_calls=0,complete=False));return 2
    if args.prepare_only:
        write(root/'PREPARATION.json',dict(cases=results,api_calls=0,complete=True));return 0
    if not args.allow_api_calls:raise ValueError('Run --prepare-only for CPU preparation or explicitly enable the authorized API jobs with --allow-api-calls.')
    runtime={str(p):sha(p) for p in sorted(HERE.rglob('*.py')) if not p.name.startswith('test_') and '__pycache__' not in p.parts}
    request=dict(schema='riskscribe.unified.execution.v1',source_run=str(source),approved_run=str(approved),cases=list(CASES),
        runtime=runtime,policy=read(HERE/'policy.json'),maximum_image_jobs_per_case=1,maximum_shared_theme_calls=1,vlm_reviews=0)
    request_path=root/'experiment.json'
    if request_path.exists() and read(request_path)!=request:
        if not args.resume_cpu_recovery:raise ValueError('Paid-run implementation changed. Use an audited CPU recovery after reconciling saved artifacts; no API calls were made.')
        previous=read(request_path)
        # A recovery can change only local interpretation/orchestration. The
        # image dispatchers, model choices and budget policy stay identical.
        for name in ('image_backend.py','masked_backend.py','budget_bootstrap/sitecustomize.py'):
            path=str(HERE/name)
            if previous['runtime'].get(path)!=runtime.get(path):raise ValueError('CPU-only recovery cannot change an image dispatcher.')
        if previous['policy']!=request['policy'] or previous['source_run']!=request['source_run'] or previous['approved_run']!=request['approved_run']:
            raise ValueError('CPU-only recovery cannot change source, policy, or model budgets.')
        history=root/'runtime_revisions'/sha(request_path);history.mkdir(parents=True,exist_ok=True)
        if not (history/'experiment.json').exists():shutil.copyfile(request_path,history/'experiment.json')
        write(history/'recovery_receipt.json',dict(reason='Recover valid individual briefs from the single retained model response; preserve already dispatched requests.',
            previous_experiment_sha256=sha(request_path),new_runtime=runtime,new_model_calls_for_recovery=0,
            existing_image_requests_repeated=False,created_at=now()))
    write(request_path,request)
    a=[k for k in CASES if read(root/'cases'/k/'execution_plan.json')['route']==ROUTE_A]
    results+=workers(source,approved,root,a,'execute_a',allow_paid=True,max_workers=args.workers)
    b=[k for k in CASES if read(root/'cases'/k/'execution_plan.json')['route']==ROUTE_B]
    from art_direction import direct_batch,recover_saved_batch
    from prompting import build_prompt
    contexts=[read(root/'cases'/k/'art_direction_context.json') for k in b]
    if contexts:
        dispatched=[k for k in b if (root/'cases'/k/'artwork/generation/image_calls.json').exists()]
        directions,brief=direct_batch(root/'theme',contexts,allow_paid=True,preserve_case_ids=dispatched)
        directions,brief=recover_saved_batch(root/'theme',contexts,preserve_case_ids=dispatched)
        for identity in b:
            folder=root/'cases'/identity;cache=source_cache(source,identity);plan=read(folder/'layout_plan.json');direction=directions[identity]
            text=build_prompt(cache,plan,direction);path=folder/'image_prompt.txt'
            if path.exists() and path.read_text(encoding='utf-8')!=text:
                if identity in dispatched:raise ValueError('A dispatched image prompt changed; no duplicate generation is permitted.')
                old_sha=sha(path);history=folder/'theme_preparation_history'/old_sha;history.mkdir(parents=True,exist_ok=True)
                for name in ('image_prompt.txt','art_direction.json'):
                    if (folder/name).is_file() and not (history/name).exists():shutil.copyfile(folder/name,history/name)
            write(folder/'art_direction.json',direction)
            path.write_text(text,encoding='utf-8')
        results+=workers(source,approved,root,b,'execute_b',allow_paid=True,max_workers=args.workers)
    return finish(root,source,approved,snapshot,results)

if __name__=='__main__':raise SystemExit(main())
