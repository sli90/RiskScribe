"""Resume the recorded comparison after execution faults, without changing fitting.

All preserved implementation files and the Word methodology stay unchanged.
Completed model responses, paintings, and successful exports are reused. The
supplemental freeze records the creative-brief validator repair and CPU import
environment before any further paid dispatch.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from copy import deepcopy
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parents[1]
ACTUAL = HERE.parent / 'methodology_actual_blueprint_comparison'
DEFAULT = PIPELINE / 'outputs/frozen_multimodel_methodology_actual_blueprint_openai_claude_20261129_v1'
CONTROL = PIPELINE / 'outputs/actual_blueprint_execution_recovery_20261129_v1'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def now():
    return datetime.now(timezone.utc).isoformat()


def uncertain_attempt(folder):
    """An unobserved response consumes its slot; never resubmit that request."""
    for ledger in Path(folder).glob('**/ledger.json'):
        if json.loads(ledger.read_text(encoding='utf-8')).get('status') == 'failed_or_uncertain':
            return True
    return False


def phase_a(r, root, identity, case):
    """Preserved Route A/B control with uncertain preparation slots skipped."""
    folder = root / 'jobs' / identity / case
    folder.mkdir(parents=True, exist_ok=True)
    saved = r.verified_terminal(folder)
    if saved:
        return saved
    job = r.initial_job(root, identity, case)
    profile, adapter = r.p().PROFILES[identity], r.adapter()
    r.emit(dict(event='case_started', profile=identity, case=case, initial_route=job['initial_route']))
    try:
        prepared = r.p().read(root / 'prepared_inputs' / case / 'result.json')
        direction = adapter.direction_a(profile, prepared['context'], folder / 'direction', allow_paid=True)
        cache = r.cache_for(root, identity, case)
        if job['initial_route'] == 'immersive_in_place':
            candidates, feedback = [], None
            for attempt in (1, 2):
                if uncertain_attempt(folder / f'prepared_{attempt:02d}'):
                    job['warnings'].append(dict(code='uncertain_request_not_retried', attempt=attempt,
                        message='The original request has an uncertain response. Its preparation slot is consumed; no redispatch.'))
                    continue
                prompt = r.modules()['earlier'].compile_prompt(direction['direction'], prepared['context'], fit_failure=feedback)
                try:
                    art = adapter.generate_prepared_page(profile, prepared['blueprint'], prompt, prepared['native_canvas'],
                        folder / f'prepared_{attempt:02d}', attempt=attempt, allow_paid=True, direction=direction['direction'])
                except r.CompletedArtworkInvalid as exc:
                    feedback = {'reason': 'Completed invalid static illustration: ' + r.p().safe_error(exc)}
                    job['warnings'].append(dict(code='completed_invalid_preparation', attempt=attempt,
                        message=r.p().safe_error(exc)))
                    continue
                artwork = dict(attempt=attempt, path=art['artwork_path'], sha256=art['artwork_sha256'])
                candidate = r.cpu('fit', dict(cache=cache, artwork=artwork), folder / f'fit_{attempt:02d}')
                candidates.append(candidate)
                feedback = candidate['row']['native_fit']
                job.update(candidates=candidates, artwork_path=artwork['path'])
                if candidate['unresolved_component_count'] == 0:
                    break
            if not candidates:
                raise ValueError('No observed valid artwork candidate is available within the original preparation budget.')
            selected = min(candidates, key=lambda row: (row['unresolved_component_count'], not row['ocr_clean'],
                row['target_pixel_union_area'], row['artwork']['attempt']))
            job.update(selected=selected, candidates=candidates, artwork_path=selected['artwork']['path'])
            planned = r.cpu('plan_a', dict(cache=cache, selected=selected), folder / 'route_a')
            if planned['status'] == 'native_pass':
                return r.publish(root, job, planned, cache)
            if planned['status'] == 'seam_prepared':
                job['execution_contract'].update(seam_dispatches=1,
                    raw_unresolved_at_seam=selected['unresolved_component_count'],
                    joint_unresolved_at_seam=len(planned['rescue']['unresolved']))
                r.contract.validate_execution(job['execution_contract'])
                edited = adapter.repair(profile, dict(cache=cache, native_canvas=prepared['native_canvas']),
                    direction['direction'], {'preparation': planned['preparation']}, folder / 'seam', allow_paid=True)
                result = r.cpu('finish_a', dict(cache=cache, selected=selected, prepared=planned, edited=edited),
                    folder / 'after_seam')
                return r.publish(root, job, result, cache)
            job.update(route='expanded_editorial_spread', route_reason=planned.get('reason'))
        spread = r.cpu('prepare_b', {'cache': cache}, folder / 'route_b')
        job.update(status='waiting_for_shared_brief', spread_plan=spread['plan'], spread_context=spread['context'],
            native_preflight=spread['preflight'], api_calls=r.ledger_counts(folder))
        r.save(folder / 'pending_b.json', job)
        return job
    except Exception as exc:
        if isinstance(exc, r.modules()['freeze'].FreezeMismatch):
            raise
        return r.paper_fallback(root, job, exc)


def snapshot(root, control, r):
    """Copy the interrupted state; never alter any completed model record."""
    receipt = control / 'interrupted_state.json'
    if receipt.is_file():
        return r.p().read(receipt)
    copied, reopen, protected, uncertainties = [], [], [], []
    for path in sorted(root.glob('jobs/*/*/job.json')):
        job = r.verified_terminal(path.parent)
        if job['status'] != 'stage_failed':
            protected.append(dict(profile=job['profile_id'], case=job['case_id'],
                final=job['final'], hashes=job['final_hashes'], job_sha256=r.p().sha(path)))
        else:
            reopen.append(str(path.resolve()))
        for source in [path] + [Path(p) for p in job.get('final', {}).values()]:
            dest = control / 'interrupted_exports' / source.relative_to(root)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dest)
            copied.append(dict(original=str(source), snapshot=str(dest), sha256=r.p().sha(dest)))
    for path in sorted(root.rglob('ledger.json')):
        ledger = r.p().read(path)
        if ledger.get('status') in {'started', 'running', 'pending', 'in_progress', 'dispatched'}:
            raise ValueError('A model request is still in flight; do not resume another controller.')
        if ledger.get('status') == 'failed_or_uncertain':
            uncertainties.append(dict(path=str(path), sha256=r.p().sha(path), status=ledger['status']))
    for name in ['BATCH_STATUS.json', 'batch_summary.json', 'failure_breakdown.json', 'GALLERY.html']:
        source = root / name
        if source.is_file():
            target = control / 'interrupted_exports' / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            copied.append(dict(original=str(source), snapshot=str(target), sha256=r.p().sha(target)))
    value = dict(created_at=now(), copied=copied, reopen_failed_jobs=reopen,
        protected_successful_exports=protected, uncertain_calls=uncertainties,
        uncertain_requests_will_be_redispatched=False, original_frozen_sources_edited=False)
    r.save(receipt, value)
    return value


def run_pool(r, root, control, tasks, state, phase, reporting):
    state.update(phase=phase, updated_at=now())
    r.save(root / 'BATCH_STATUS.json', state)
    results = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(fn, *args): args for fn, args in tasks}
        while futures:
            done, _ = wait(futures, timeout=20, return_when=FIRST_COMPLETED)
            for future in done:
                futures.pop(future)
                results.append(future.result())
            state.update(completed_jobs=len(list(root.glob('jobs/*/*/job.json'))), updated_at=now())
            r.save(root / 'BATCH_STATUS.json', state)
            r.save(control / 'STATUS.json', state)
            r.emit(dict(event='heartbeat', phase=phase, completed_jobs=state['completed_jobs'], remaining=len(futures)))
            if done:
                reporting.build(root, complete=False)
    return results


def execute(args):
    root, control = Path(args.output).resolve(), Path(args.control).resolve()
    if root != DEFAULT.resolve() or not control.is_relative_to((PIPELINE / 'outputs').resolve()):
        raise ValueError('This supplemental recovery is bound to the interrupted actual-blueprint run.')
    if (root / '.controller.lock').exists():
        raise ValueError('The original controller is registered. Do not launch two controllers.')
    sys.path.insert(0, str(ACTUAL))
    r = load('_preserved_actual_controller_recovery', ACTUAL / 'runner.py')
    m = r.modules()
    m['freeze'].assert_frozen(root)
    m['freeze'].assert_frozen(r.SOURCE)
    r.contract.verify_authority()
    control.mkdir(parents=True, exist_ok=True)
    snapshot_state = snapshot(root, control, r)
    provider = load('_supplemental_recovery_provider', HERE / 'recovery_provider.py')
    # The adapter is independently loaded; use its exception identity so a
    # completed invalid SVG consumes only its existing preparation slot.
    r.CompletedArtworkInvalid = provider.CompletedArtworkInvalid
    cpu = load('_supplemental_recovery_cpu', HERE / 'recovery_cpu.py')
    reporting = load('_supplemental_recovery_reporting', HERE / 'reporting.py')
    tests = r.p().read(control / 'OFFLINE_TESTS.json')
    if not tests.get('passed'):
        raise ValueError('The supplemental offline tests must pass before dispatch.')
    config = dict(schema='riskscribe.actual_blueprint_execution_recovery.v1', original_run=str(root),
        original_freeze_sha256=r.p().sha(root / 'freeze_manifest.json'), profiles=list(r.PROFILES), cases=list(r.CASES),
        methodology_changed=False, route_decisions_changed=False, fitting_policy_changed=False,
        original_successful_exports_preserved=True, all_saved_direction_responses_reused=True,
        creative_word_and_prose_digit_limits_removed=True, supplementary_scene_color_names_allowed=True,
        required_schema_and_exact_grounding_retained=True, missing_CPU_module_search_path_fixed=True,
        failed_partial_CPU_stages_preserved=True, uncertain_requests_redispatched=False,
        uncertain_preparation_slot_consumed=True, preparation_budget_unchanged=2, postfit_seam_budget_unchanged=1,
        scene_guide='actual native infographic blueprint plus original grounded compiled prompt',
        blocking_VLM_calls=0, frozen_source_files_edited=False)
    protocol = control / 'protocol.json'
    if protocol.is_file() and r.p().read(protocol) != config:
        raise ValueError('The supplemental protocol cannot change after freezing.')
    r.save(protocol, config)
    response_files = []
    for folder in root.glob('jobs/*/*/direction'):
        response_files += [p for p in folder.rglob('*') if p.is_file() and
            ('api' in p.relative_to(folder).parts or p.name in {'adapter_request.json', 'raw_direction.json', 'raw_direction_validation.json'})]
    specs = [dict(path=HERE, patterns=['*.py', '*.md'], recursive=False), protocol, control / 'OFFLINE_TESTS.json',
        control / 'interrupted_state.json', root / 'freeze_manifest.json']
    specs += response_files + [Path(row['snapshot']) for row in snapshot_state['copied']]
    manifest = m['freeze'].create_manifest(control, specs, config)
    os.environ.update(RISKSCRIBE_FROZEN_ROOT=str(root),
        RISKSCRIBE_EXPECTED_FREEZE_SHA=r.p().read(root / 'freeze_manifest.json')['manifest_sha256'],
        RISKSCRIBE_EXPECTED_PREPARED_SHA=r.p().sha(root / 'prepared_input_hashes.json'), PYTHONDONTWRITEBYTECODE='1')
    original_guard = r.p().frozen_check
    def guard():
        original_guard()
        m['freeze'].assert_frozen(control, expected_manifest_sha256=manifest['manifest_sha256'])
    r.p().frozen_check = guard
    guard()
    original_earlier = m['earlier']
    m['earlier'] = provider.relaxed_earlier_proxy(original_earlier)
    r.adapter = lambda: provider.RecoveryProviders(r.p(), original_earlier, m['earlier_image'], m['spread'], m['prompting'])
    r.cpu = cpu.install(r, control)
    r.p().CPU_LOCK = r.ReentrantCapacityLimiter(2)
    if not args.allow_api_calls:
        r.emit(dict(status='prepared_no_api_calls', control=str(control), original_run=str(root)))
        return 0
    for identity in r.PROFILES:
        r.p().credential(r.p().PROFILES[identity])
    lock = root / '.controller.lock'
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    os.write(fd, str(os.getpid()).encode()); os.close(fd)
    state = dict(status='running', phase='execution_recovery', planned_jobs=40, completed_jobs=0,
        started_at_utc=now(), supplemental_control=str(control), gemini_enabled=False, methodology_changed=False)
    m['timing'].configure(root, redactor=r.p().safe_error)
    try:
        for path in snapshot_state['reopen_failed_jobs']:
            target = Path(path)
            if target.is_file() and r.p().read(target).get('status') == 'stage_failed':
                target.unlink()
        reporting.build(root, complete=False)
        prepared = run_pool(r, root, control, [(phase_a, (r, root, identity, case)) for case in r.CASES for identity in r.PROFILES],
            state, 'prepared_artwork_and_route_A', reporting)
        tasks = []
        for identity in r.PROFILES:
            cohort = [job for job in prepared if not job.get('terminal') and job['profile_id'] == identity]
            if not cohort:
                continue
            shared = r.adapter().direction_b_batch(r.p().PROFILES[identity], [job['spread_context'] for job in cohort],
                root / 'theme' / identity, allow_paid=True)
            metadata = dict(path=str(root / 'theme' / identity), served_cases=len(cohort), physical_calls=shared.get('model_calls', 0))
            tasks += [(r.phase_b, (root, identity, job['case_id'], shared['briefs'][job['case_id']], metadata)) for job in cohort]
        run_pool(r, root, control, tasks, state, 'expanded_route_B', reporting)
        outcomes = [r.p().read(root / 'jobs' / identity / case / 'job.json') for identity in r.PROFILES for case in r.CASES]
        protected = snapshot_state['protected_successful_exports']
        identity_passed = all(r.p().sha(row['final'][kind]) == digest for row in protected for kind, digest in row['hashes'].items())
        audit = dict(all40_terminal=len(outcomes) == 40 and all(job.get('terminal') for job in outcomes),
            original_freeze=m['freeze'].verify_frozen(root), supplemental_freeze=m['freeze'].verify_frozen(control),
            preserved_source_freeze=m['freeze'].verify_frozen(r.SOURCE), methodology=r.contract.verify_authority(),
            existing_successful_exports_pixel_files_unchanged=identity_passed,
            records=[dict(profile_id=job['profile_id'], case_id=job['case_id'], status=job['status'],
                contract=r.contract.validate_execution(job['execution_contract']),
                final_hashes_exact=all(r.p().sha(job['final'][kind]) == digest for kind, digest in job['final_hashes'].items())) for job in outcomes],
            artistic_approval_claimed=False, diagnostics_passive=True, model_calls_during_audit=0)
        audit['passed'] = audit['all40_terminal'] and identity_passed and all(audit[key]['passed'] for key in
            ['original_freeze', 'supplemental_freeze', 'preserved_source_freeze']) and all(row['final_hashes_exact'] for row in audit['records'])
        r.save(control / 'final_audit.json', audit)
        r.save(root / 'final_audit.json', audit)
        reporting.build(root, complete=True)
        state.update(status='complete' if audit['passed'] else 'audit_failed', completed_jobs=40,
            final_audit_passed=audit['passed'], completed_full_pipeline=sum(job['status'] == 'exported' for job in outcomes),
            execution_fallbacks=sum(job['status'] == 'stage_failed' for job in outcomes))
    except BaseException as exc:
        state.update(status='interrupted' if isinstance(exc, KeyboardInterrupt) else 'failed', error=r.p().safe_error(exc))
        raise
    finally:
        state.update(finished_at_utc=now(), updated_at=now())
        r.save(root / 'BATCH_STATUS.json', state)
        r.save(control / 'STATUS.json', state)
        lock.unlink(missing_ok=True)
    return 0 if state['status'] == 'complete' else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default=str(DEFAULT))
    parser.add_argument('--control', default=str(CONTROL))
    parser.add_argument('--allow-api-calls', action='store_true')
    return execute(parser.parse_args())


if __name__ == '__main__':
    raise SystemExit(main())
