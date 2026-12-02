"""Export every canonical case with deterministic CPU-only component backing."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import traceback

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from common import PIPELINE, now, read, write, sha, freeze_inputs, verify_inputs, select_attempt, offline_only


def source_cache(source_run, case_id):
    path = HERE.parent / 'adaptive_decoration_v2' / 'provenance.py'
    spec = importlib.util.spec_from_file_location('nonblocking_frozen_provenance', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.cached_case(source_run, case_id)


def plain(value):
    """Exclude runtime masks/callbacks while keeping measured JSON diagnostics."""
    if isinstance(value, np.ndarray):
        return None
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, Path):
        return str(value.resolve())
    if callable(value):
        return None
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()
                if not isinstance(item, np.ndarray) and not callable(item) and key != 'geometry'}
    if isinstance(value, (tuple, list)):
        return [plain(item) for item in value]
    return value


def evaluate_ocr(path):
    sys.path.insert(0, str(HERE.parent/'adaptive_decoration_v2'))
    try:
        from ocr_gate import inspect_artwork
        return inspect_artwork(path)
    except Exception as error:
        return dict(status='unavailable', detections=[], error_type=type(error).__name__, error=str(error),
                    passive=True, export_veto=False, api_calls=0)
    finally:
        if str(HERE.parent/'adaptive_decoration_v2') in sys.path:
            sys.path.remove(str(HERE.parent/'adaptive_decoration_v2'))


def process_case(source_run, output, case_id, *, fallback_only=False, geometry_cache=None):
    # Local diagnostics can never authorize a model call. The network guard
    # also removes inherited API credentials for every child renderer.
    with offline_only() as network:
        return _process_case(source_run, output, case_id, network, fallback_only=fallback_only,geometry_cache=geometry_cache)


def _process_case(source_run, output, case_id, network, *, fallback_only=False, geometry_cache=None):
    import native as native_cpu
    from backing import render_backings
    cache = source_cache(source_run, case_id)
    folder = Path(output).resolve()/'cases'/case_id
    folder.mkdir(parents=True, exist_ok=True)
    report_path = folder/'report.json'
    request = dict(schema='riskscribe.nonblocking_cpu_request.v1', case_id=case_id,
        source_svg_sha256=cache['source_svg_sha256'], source_input_sha256=cache['input_sha256'],
        artwork_sha256=[row['sha256'] for row in cache['artworks']], policy_sha256=sha(HERE/'policy.json'),
        code_sha256={path.name:sha(path) for path in sorted(HERE.glob('*.py')) if not path.name.startswith('test_')},
        geometry_cache=str(Path(geometry_cache).resolve()) if geometry_cache else None,
        api_calls=0, export_veto=False)
    request_path=folder/'request.json'
    if request_path.exists() and read(request_path)!=request:
        raise ValueError('Experiment source or implementation changed; use a new output directory.')
    if (folder/'manifest.json').exists():
        manifest=read(folder/'manifest.json')
        if all((folder/name).is_file() and sha(folder/name)==value for name,value in manifest['files'].items()):
            return read(report_path)
        raise ValueError('A completed experiment export changed; preserve it for inspection.')
    write(request_path,request)
    selected_art=cache['artworks'][0]
    if fallback_only and (folder/'attempt_selection.json').is_file():
        prior_attempt=read(folder/'attempt_selection.json')['selected_attempt']
        selected_art=next(row for row in cache['artworks'] if row['attempt']==prior_attempt)
    evaluation_rows=[];evaluations=[];errors=[];chosen=None;geometry=None;backing_result=None;final=None
    discarded_backing_diagnostics=None
    original=folder/'original_layout.png'
    try:
        native_cpu.render_original(cache, original)
    except Exception as error:
        errors.append(dict(stage='original_layout_preview',error_type=type(error).__name__,error=str(error)))
    for art in ([] if fallback_only else cache['artworks']):
        work=folder/f"attempt_{art['attempt']:02d}"
        work.mkdir(exist_ok=True)
        print(json.dumps(dict(case_id=case_id,stage='raw_cpu_evaluation',attempt=art['attempt'])),flush=True)
        try:
            cached_geometry=Path(geometry_cache).resolve()/case_id/f"attempt_{art['attempt']:02d}"/'geometry' if geometry_cache else None
            if cached_geometry and (cached_geometry/'geometry.json').is_file():
                geom=native_cpu.reuse_geometry(cache,cached_geometry,artwork=art['path'],
                    path_remap=(str(folder),str(Path(geometry_cache).resolve()/case_id)))
                write(work/'geometry_reuse.json',plain(geom.get('geometry_reuse',{})))
            else:
                geom=native_cpu.prepare_geometry(cache,work/'geometry',artwork=art['path'])
            result=native_cpu.evaluate_raw(art['path'],geom,work/'readability')
            result.update(attempt=art['attempt'],artwork_path=art['path'],artwork_sha256=art['sha256'],
                          ocr=evaluate_ocr(art['path']),geometry=geom)
            evaluations.append(result)
            row=plain(result);evaluation_rows.append(row);write(work/'raw_readability.json',row)
        except Exception as error:
            detail=dict(stage='raw_cpu_evaluation',attempt=art['attempt'],error_type=type(error).__name__,error=str(error))
            errors.append(detail);write(work/'evaluation_error.json',detail)
    try:
        if fallback_only:
            raise RuntimeError('Worker recovery requested: export complete source geometry; inspect execution.log for the earlier error.')
        if not evaluations:
            raise RuntimeError('Both bounded CPU evaluations failed; exporting the complete original native layout.')
        chosen,selection=select_attempt(evaluations)
        selected_art=next(row for row in cache['artworks'] if row['attempt']==chosen['attempt'])
        geometry=chosen['geometry']
        write(folder/'attempt_selection.json',selection)
        components=chosen['components']
        raw=np.asarray(Image.open(selected_art['path']).convert('RGB'))
        print(json.dumps(dict(case_id=case_id,stage='procedural_component_backing',attempt=selected_art['attempt'])),flush=True)
        backing_result=render_backings(raw,components,art_direction=read(cache['art_direction_path']),
            seed=int(case_id.rsplit('_',1)[-1]),
            opacity_evaluator=lambda row,pixels:native_cpu.component_contrast(pixels,geometry,row['component_id']))
        adapted=folder/'adapted_artwork.png'
        Image.fromarray(backing_result['artwork']).save(adapted)
        Image.fromarray(np.rint(np.clip(backing_result['alpha'],0,1)*255).astype(np.uint8)).save(folder/'backing_alpha.png')
        write(folder/'backing.json',plain(backing_result))
        print(json.dumps(dict(case_id=case_id,stage='native_export_and_passive_diagnostics')),flush=True)
        final=native_cpu.render_final(adapted,geometry,folder)
    except Exception as error:
        errors.append(dict(stage='composition',error_type=type(error).__name__,error=str(error),
                           note='Failure is diagnostic only. The complete original native groups are exported.'))
        if backing_result is not None:
            discarded_backing_diagnostics=plain(backing_result.get('diagnostics',{}))
            backing_result=None
        final=native_cpu.fallback_original(cache,selected_art['path'],folder)
    # A preview is ancillary. Recover it from an exact-source renderer if its
    # Chromium preview failed, without replacing the decorated output.
    if not original.is_file():
        try:
            import cairosvg
            cairosvg.svg2png(url=cache['source_svg'],write_to=str(original))
        except Exception as error:
            errors.append(dict(stage='original_preview_fallback',error_type=type(error).__name__,error=str(error)))
    diagnostics=plain(final.get('diagnostics',{}))
    for value in diagnostics.values():
        if isinstance(value,dict):value.update(passive=True,export_veto=False)
    backing_diag=plain(backing_result.get('diagnostics',{})) if backing_result else {}
    coverage=float(backing_diag.get('coverage_fraction',0.))
    if backing_result is not None and not coverage:
        coverage=float(np.mean(backing_result['alpha']>0))
    backing_diag['coverage_fraction']=coverage
    backing_diag['coverage_percent']=100*coverage
    backing_diag['procedural_only']=True
    diagnostic_failures=any(isinstance(value,dict) and value.get('passed') is False for value in diagnostics.values())
    report=dict(schema='riskscribe.nonblocking_cpu_case.v1',case_id=case_id,status='exported',
        exported=True,diagnostic_failures_do_not_block_export=True,
        exported_despite_diagnostic_failures=diagnostic_failures,export_veto=False,
        generated_at=now(),source_svg_sha256=cache['source_svg_sha256'],source_input_sha256=cache['input_sha256'],
        source_run=str(Path(source_run).resolve()),selected_attempt=selected_art['attempt'],
        selected_artwork_sha256=selected_art['sha256'],mode='native_source_fallback' if final.get('original_geometry_fallback') else ('adaptive_backing' if coverage else 'raw_clean'),
        original_layout_path=str(original),final_png_path=str(folder/'final_infographic.png'),
        final_svg_path=str(folder/'final_infographic.svg'),artwork_path=str(folder/'adapted_artwork.png') if backing_result else selected_art['path'],
        backing=backing_diag,backing_islands=plain(backing_result.get('islands',[])) if backing_result else [],
        backing_components=plain(backing_result.get('components',[])) if backing_result else [],
        paper_sample=plain(backing_result.get('paper_sample',{})) if backing_result else {},
        raw_component_metrics=plain(chosen.get('components',[])) if chosen else [],
        attempt_evaluations=evaluation_rows,diagnostics=diagnostics,errors=errors,
        hero_excluded_count=sum(bool(row.get('hero_dark')) for row in chosen['components']) if chosen else 0,
        maximum_font_floor_relaxation=.15,api_calls=0,image_generations=0,masked_edits=0,vlm_reviews=0,
        model_calls=dict(total=0,image_generations=0,masked_edits=0,vlm_visual_reviews=0),
        geometry_fallback=bool(final.get('original_geometry_fallback') or (geometry and geometry.get('original_geometry_fallback'))),
        geometry_cache_used=bool(geometry and geometry.get('geometry_reuse')),
        native_geometry=plain(geometry) if geometry and not final.get('original_geometry_fallback') else None,
        discarded_backing_diagnostics=discarded_backing_diagnostics,
        network=plain(network),manual_per_case_edits=False,artistic_approval_claimed=False)
    write(report_path,report)
    files={name:sha(folder/name) for name in ('final_infographic.png','final_infographic.svg','report.json')}
    write(folder/'manifest.json',dict(schema='riskscribe.nonblocking_exports.v1',exported=True,
                                    diagnostic_veto=False,files=files))
    print(json.dumps(dict(case_id=case_id,stage='exported',mode=report['mode'],coverage_percent=100*coverage)),flush=True)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-run',type=Path,default=PIPELINE/'outputs/automatic_20_cases_20261125_run03')
    parser.add_argument('--preserve-run',type=Path,default=PIPELINE/'outputs/automatic_20_cases_20261126_run06')
    parser.add_argument('--output',type=Path,default=PIPELINE/'outputs/nonblocking_20_cases_cpu_v1')
    parser.add_argument('--case',help='Internal worker or explicit CPU-only single-case smoke test.')
    parser.add_argument('--fallback-only',action='store_true',help='Complete native source export after an unexpected worker error; never calls a model.')
    parser.add_argument('--geometry-cache',type=Path,help='Read-only, hash-verified CPU geometry cache; does not reuse any earlier backing.')
    parser.add_argument('--workers',type=int,choices=(1,2,3),default=3)
    args=parser.parse_args()
    if args.geometry_cache is None:
        checkpoint=args.output.resolve()/'development_checkpoint/baseline/cases'
        if checkpoint.is_dir():args.geometry_cache=checkpoint
    if args.case:
        process_case(args.source_run,args.output,args.case,fallback_only=args.fallback_only,geometry_cache=args.geometry_cache)
        return 0
    root=args.output.resolve();root.mkdir(parents=True,exist_ok=True)
    snapshot=freeze_inputs(root,[args.source_run,args.preserve_run])
    cases=[row['case_id'] for row in read(args.source_run/'batch_manifest.json')['cases']]
    if set(cases)!={f'case_{number:02d}' for number in range(1,21)}:
        raise ValueError('The experiment requires the complete original twenty-case cohort.')
    write(root/'experiment.json',dict(schema='riskscribe.nonblocking_experiment.v1',
        source_run=str(args.source_run.resolve()),preserved_run=str(args.preserve_run.resolve()),
        geometry_cache=str(args.geometry_cache.resolve()) if args.geometry_cache else None,
        case_ids=cases,policy=read(HERE/'policy.json'),started_at=now(),api_calls=0,
        runtime={str(path):sha(path) for path in sorted(HERE.glob('*.py')) if not path.name.startswith('test_')}))
    def worker(case_id):
        folder=root/'cases'/case_id;folder.mkdir(parents=True,exist_ok=True)
        environment=dict(os.environ,OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',
                         HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
        for key in ('OPENAI_API_KEY','OPENAI_ADMIN_KEY','HF_TOKEN'):
            environment.pop(key,None)
        command=[sys.executable,str(HERE/'run.py'),'--source-run',str(args.source_run.resolve()),
                 '--output',str(root),'--case',case_id]
        if args.geometry_cache:command+=['--geometry-cache',str(args.geometry_cache.resolve())]
        with (folder/'execution.log').open('a',encoding='utf-8') as stream:
            completed=subprocess.run(command,stdout=stream,stderr=subprocess.STDOUT,env=environment)
            files=('final_infographic.png','final_infographic.svg','report.json')
            if completed.returncode or not all((folder/name).is_file() for name in files):
                stream.write('\nUnexpected worker failure: recovering complete original native composition.\n');stream.flush()
                completed=subprocess.run(command+['--fallback-only'],stdout=stream,stderr=subprocess.STDOUT,env=environment)
        return case_id,completed.returncode
    results=[]
    with offline_only() as network:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            jobs=[pool.submit(worker,case_id) for case_id in cases]
            for job in as_completed(jobs):
                identity,code=job.result();results.append(dict(case_id=identity,exit_code=code))
                print(json.dumps(dict(finished=len(results),total=len(cases),case_id=identity,exit_code=code)),flush=True)
        from reporting import generate
        summary=generate(root)
        preservation=verify_inputs(snapshot)
        cached_paintings=[]
        for identity in cases:
            cached=source_cache(args.source_run,identity)
            cached_paintings.extend(dict(case_id=identity,attempt=row['attempt'],sha256=row['sha256'],
                                         unchanged=sha(row['path'])==row['sha256']) for row in cached['artworks'])
        exports={identity:all((root/'cases'/identity/name).is_file() for name in ('final_infographic.png','final_infographic.svg','report.json'))
                 for identity in cases}
        write(root/'experiment_audit.json',dict(schema='riskscribe.nonblocking_experiment_audit.v1',
            generated_at=now(),all_twenty_exported=all(exports.values()),export_count=sum(exports.values()),
            exports=exports,prior_runs_preserved=preservation,workers=results,
            cached_paintings=cached_paintings,all_cached_paintings_unchanged=all(row['unchanged'] for row in cached_paintings),
            diagnostic_pass_rates=summary.get('diagnostic_pass_rates'),backing=summary.get('backing'),
            api_calls=0,image_generations=0,masked_edits=0,vlm_reviews=0,network=network,
            diagnostic_veto=False,artistic_approval_claimed=False))
    return 0 if all(exports.values()) and preservation['passed'] else 2


if __name__=='__main__':
    raise SystemExit(main())
