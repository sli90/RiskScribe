"""Isolated intake, automatic Route A/B execution and live result reporting."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

from . import intake, reporting

ROOT = Path(__file__).resolve().parent.parent


def now():
    return datetime.now(timezone.utc).isoformat()


def configuration(r, paths, models):
    return dict(schema='riskscribe.isolated.pipeline.v1', input_files=[dict(path=str(p), sha256=intake.sha(p)) for p in paths],
        models=[dict(r.p().PROFILES[m]) for m in models],
        method='actual_informative_blueprint_plus_grounded_brief_then_Route_A_or_B',
        original_canvas_route_A=True, automatic_escalation_to_B=True,
        font_floor_relaxation=.15, maximum_preparation_candidates=2,
        conditional_second_candidate=True, maximum_seam_repairs=1,
        raw_and_joint_unresolved_for_seam=[1, 2], maximum_route_B_full_spreads=1,
        full_page_generations_after_seam=0, blocking_VLM_reviews=0,
        diagnostics_passive=True, text_contrast=4.5, quantitative_contrast=3., eligible_fraction=.99,
        svg_filter_percentage_limit=200, automatic_model_substitution=False,
        selected_historical_route_constraints_are_not_default_policy=True)


def pool(r, root, tasks, cases, models, state, phase):
    state.update(phase=phase, updated_at=now()); r.save(root / 'BATCH_STATUS.json', state)
    values = []
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(fn, *args) for fn, args in tasks]
        while futures:
            done, pending = wait(futures, timeout=20, return_when=FIRST_COMPLETED)
            for future in done:
                values.append(future.result())
            futures = list(pending)
            summary = reporting.build(r, root, cases, models)
            state.update(completed_jobs=summary['completed'], updated_at=now())
            r.save(root / 'BATCH_STATUS.json', state)
            r.emit(dict(event='heartbeat', phase=phase, completed=state['completed_jobs'],
                total=state['planned_jobs'], phase_tasks_remaining=len(futures)))
    return values


def freeze(r, output, cfg):
    # Freeze the curated source inventory, not temporary files created by
    # renderers or caches beneath an engine directory during execution.
    inventory = intake.read(ROOT / 'provenance/engine_copy_manifest.json')
    engine_files = [ROOT / row['packaged'] for row in inventory['files']]
    specs = [ROOT / 'run.py', dict(path=ROOT / 'app', patterns=['*.py'], recursive=True),
        *engine_files, ROOT / 'provenance/engine_copy_manifest.json', ROOT / 'provenance/assets.json',
        dict(path=ROOT / 'config', patterns=['*.json'], recursive=True),
        dict(path=ROOT / 'assets', patterns=['*.json', '*.txt', '*.docx'], recursive=True),
        dict(path=ROOT / 'tools', patterns=['*.py', '*.json'], recursive=True),
        output / 'protocol.json', output / 'prepared_input_hashes.json',
        dict(path=output / 'inputs', patterns=['*.json'], recursive=True),
        dict(path=output / 'source_packets', patterns=['*.svg', '*.json', '*.zip'], recursive=True),
        dict(path=output / 'prepared_inputs', patterns=['result.json', 'informative_blueprint.png'], recursive=True)]
    manifest = r.modules()['freeze'].create_manifest(output, specs, cfg)
    os.environ.update(RISKSCRIBE_FROZEN_ROOT=str(output),
        RISKSCRIBE_EXPECTED_FREEZE_SHA=manifest['manifest_sha256'],
        RISKSCRIBE_EXPECTED_PREPARED_SHA=intake.sha(output / 'prepared_input_hashes.json'))
    return manifest


def execute(args):
    if args.doctor:
        from .doctor import check
        result = check(ROOT)
        print(json.dumps(result, indent=2))
        return 0 if result.get('passed') else 1
    if args.verify_offline:
        from .verify import verify
        result = verify(ROOT)
        print(json.dumps(result, indent=2))
        return 0 if result.get('passed') else 1
    if args.prepare_only and args.allow_api_calls:
        raise ValueError('Choose --prepare-only or --allow-api-calls, not both.')
    if not args.input:
        raise ValueError('Specify --input with a verified SVG or packet.')
    if args.allow_api_calls:
        from dotenv import load_dotenv
        credentials = Path(args.env_file).resolve() if args.env_file else ROOT / '.env'
        load_dotenv(credentials, override=False)
    source = Path(args.input)
    if not source.is_absolute():
        source = ROOT / source
    paths = intake.inputs(source)
    output = Path(args.output) if args.output else Path('outputs') / datetime.now(timezone.utc).strftime('run_%Y%m%dT%H%M%SZ')
    if not output.is_absolute():
        output = ROOT / output
    output = output.resolve()
    if not output.is_relative_to((ROOT / 'outputs').resolve()) or output == (ROOT / 'outputs').resolve():
        raise ValueError('Choose a separate run directory inside this package\'s outputs folder.')
    output.mkdir(parents=True, exist_ok=True)
    lock = output / '.controller.lock'
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise ValueError('This run already has a registered controller; do not start another copy.')
    os.write(fd, str(os.getpid()).encode()); os.close(fd)
    state = dict(status='preparing', started_at=now(), model_calls_authorized=bool(args.allow_api_calls))
    try:
        # Clear any caller's prior-run freeze before constructing this run.
        for name in ('RISKSCRIBE_FROZEN_ROOT', 'RISKSCRIBE_EXPECTED_FREEZE_SHA', 'RISKSCRIBE_EXPECTED_PREPARED_SHA'):
            os.environ.pop(name, None)
        from .runtime import setup
        r = setup(ROOT, output)
        r.contract.verify_authority()
        cfg = configuration(r, paths, args.models)
        protocol = output / 'protocol.json'
        if protocol.is_file() and r.p().read(protocol) != cfg:
            raise ValueError('This output belongs to another input/model configuration. Use a fresh output directory.')
        r.save(protocol, cfg)
        infos = intake.prepare(r, ROOT, output, paths)
        cases = [info['case_id'] for info in infos]
        r.CASES, r.PROFILES = tuple(cases), tuple(args.models)
        freeze(r, output, cfg)
        reporting.build(r, output, cases, args.models)
        if not args.allow_api_calls:
            state.update(status='prepared_no_api_calls', cases=len(cases), profiles=args.models, api_calls=0)
            r.emit(dict(status=state['status'], cases=len(cases), profiles=args.models,
                gallery=str(output / 'GALLERY.html'), model_calls=0))
            return 0
        for model in args.models:
            r.p().credential(r.p().PROFILES[model])
        state.update(status='running', planned_jobs=len(cases) * len(args.models), completed_jobs=0)
        r.modules()['timing'].configure(output, redactor=r.p().safe_error)
        prepared = pool(r, output, [(r.phase_a, (output, model, case)) for case in cases for model in args.models],
            cases, args.models, state, 'actual_blueprint_artwork_and_route_A')
        spread_tasks = []
        for model in args.models:
            cohort = [job for job in prepared if not job.get('terminal') and job['profile_id'] == model]
            if not cohort:
                continue
            shared = r.adapter().direction_b_batch(r.p().PROFILES[model], [job['spread_context'] for job in cohort],
                output / 'theme' / model, allow_paid=True)
            metadata = dict(path=str(output / 'theme' / model), served_cases=len(cohort), physical_calls=shared.get('model_calls', 0))
            spread_tasks.extend((r.phase_b, (output, model, job['case_id'], shared['briefs'][job['case_id']], metadata)) for job in cohort)
        if spread_tasks:
            pool(r, output, spread_tasks, cases, args.models, state, 'expanded_route_B')
        jobs = [r.verified_terminal(output / 'jobs' / model / case) for case in cases for model in args.models]
        checks = [dict(case_id=j['case_id'], profile_id=j['profile_id'], outcome=j.get('execution_outcome'),
            policy=r.contract.validate_execution(j['execution_contract']),
            hashes_exact=all(r.p().sha(j['final'][kind]) == digest for kind, digest in j['final_hashes'].items()),
            diagnostics=j.get('diagnostics'), api_calls=j['api_calls']) for j in jobs]
        source_check = r.modules()['freeze'].verify_frozen(output)
        audit = dict(passed=all(job and job.get('terminal') for job in jobs) and source_check['passed'] and
            all(row['hashes_exact'] for row in checks), records=checks, source_freeze=source_check,
            methodology=r.contract.verify_authority(), artistic_approval_claimed=False, model_calls_during_audit=0)
        r.save(output / 'final_audit.json', audit)
        summary = reporting.build(r, output, cases, args.models, complete=True)
        state.update(status='complete_with_fallbacks' if any('fallback' in row['outcome'] for row in summary['records']) else 'complete',
            completed_jobs=len(jobs), final_audit_passed=audit['passed'])
        r.emit(dict(status=state['status'], completed_jobs=len(jobs), gallery=str(output / 'GALLERY.html')))
        return 0 if audit['passed'] else 1
    except BaseException as exc:
        state.update(status='failed', error=safe_error(exc))
        raise
    finally:
        state.update(finished_at=now())
        # No credential values or request bodies are included in this summary.
        (output / 'BATCH_STATUS.json').write_text(json.dumps(state, indent=2), encoding='utf-8')
        lock.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', help='Verified SVG, one-case ZIP, or directory of packet files.')
    parser.add_argument('--models', nargs='+', choices=('gpt', 'claude', 'gemini'), default=['gpt'])
    parser.add_argument('--output', help='New or matching run directory under outputs/.')
    parser.add_argument('--prepare-only', action='store_true', help='Measure inputs and produce local blueprints with zero API calls (also the default).')
    parser.add_argument('--allow-api-calls', action='store_true', help='Explicitly permit the selected providers to generate art/direction within the recorded budgets.')
    parser.add_argument('--env-file', help='Optional credential .env path; credentials are never copied into run artifacts.')
    parser.add_argument('--doctor', action='store_true', help='Check local dependencies and tools; no model calls.')
    parser.add_argument('--verify-offline', action='store_true', help='Check source integrity, local tools, and import isolation; no model calls.')
    args = parser.parse_args()
    if len(set(args.models)) != len(args.models):
        parser.error('Each model may be listed only once.')
    try:
        return execute(args)
    except Exception as exc:
        print('RiskScribe decoration stopped: ' + safe_error(exc), file=sys.stderr)
        return 1


def safe_error(error):
    value = str(error)
    for key, secret in os.environ.items():
        if secret and len(secret) >= 8 and any(word in key.upper() for word in ('KEY', 'TOKEN', 'SECRET', 'PASSWORD', 'CLAUDE_API', 'GEMINI_IMAGE')):
            value = value.replace(secret, '[REDACTED]')
    return value
