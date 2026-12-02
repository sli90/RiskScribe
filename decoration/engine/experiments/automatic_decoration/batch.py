"""Run the unchanged single-case controller for every packet in a batch ZIP."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import zipfile

from defusedxml import ElementTree as SafeET
import intake

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]

def now(): return datetime.now(timezone.utc).isoformat()
def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path): return json.loads(Path(path).read_text(encoding='utf-8'))
def write(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.writing')
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    os.replace(temporary, path)

def reusable_generation(previous_root, case):
    """Use all previously completed paintings in order, never choose one by eye."""
    previous_root = Path(previous_root).resolve()
    manifest = read(previous_root / 'batch_manifest.json')
    matching = [row for row in manifest['cases'] if row['case_id'] == case['case_id']]
    if len(matching) != 1: raise ValueError('Cached batch case is ambiguous or missing.')
    prior = matching[0]
    if any(prior[key] != case[key] for key in ('input_sha256', 'source_svg_sha256', 'archive_source')):
        raise ValueError('Cached generation belongs to different source content.')
    if sha(previous_root / prior['input_path']) != case['input_sha256']:
        raise ValueError('Original cached input packet changed.')
    folder = previous_root / 'cases' / case['case_id']
    ledger_path = folder / 'artwork/image_calls.json'
    if not ledger_path.exists(): return None
    request = read(folder / 'run_request.json')
    if request['input_sha256'] != case['input_sha256'] or request.get('artwork_replay_sha256'):
        raise ValueError('Only an original generation for the exact same packet may supply cached artwork.')
    ledger = read(ledger_path)
    if not ledger or len(ledger) > 2: raise ValueError('Cached generation exceeds the original image budget.')
    rows = []
    for index, row in enumerate(ledger, 1):
        if row.get('semantic_attempt') != index or row.get('model_requested') != 'gpt-image-2':
            raise ValueError('Cached image model or attempt ordering differs from the allowed workflow.')
        if row.get('status') != 'completed':
            raise ValueError('An uncertain or failed cached image request cannot be automatically repeated.')
        art, raw = Path(row['artwork_path']).resolve(), Path(row['raw_artwork_path']).resolve()
        if not art.is_relative_to(folder.resolve()) or not raw.is_relative_to(folder.resolve()):
            raise ValueError('Cached artwork leaves its original case output.')
        if sha(art) != row['artwork_sha256'] or sha(raw) != row['raw_artwork_sha256']:
            raise ValueError('Cached model artwork changed.')
        rows.append({'path': str(art), 'sha256': sha(art), 'semantic_attempt': index,
                     'raw_path': str(raw), 'raw_sha256': sha(raw)})
    direction = folder / 'art_direction'
    if read(direction / 'art_direction_context.json')['source_sha256'] != case['source_svg_sha256']:
        raise ValueError('Cached theme was generated for a different source SVG.')
    files = [ledger_path, folder / 'run_request.json']
    files += [p for p in direction.iterdir() if p.is_file() and p.suffix in {'.json', '.txt'}]
    return {'schema': 'riskscribe.verified_generation_reuse.v1', 'source_case': str(folder),
            'input_sha256': case['input_sha256'], 'source_svg_sha256': case['source_svg_sha256'],
            'artworks_in_original_attempt_order': rows, 'original_image_jobs': len(rows),
            'new_image_jobs': 0, 'original_generation_files': {str(p): sha(p) for p in files},
            'selection': 'All completed source-matching attempts, in original order; no manual selection.'}

def prepare_batch(archive_path, output, reuse_generated_from=None):
    archive_path = Path(archive_path).resolve(); output = Path(output).resolve()
    if archive_path.stat().st_size > intake.MAX_UPLOAD_BYTES:
        raise ValueError('Batch upload exceeds the existing 64 MiB limit.')
    request = {'schema': 'riskscribe.automatic_batch.v1', 'archive_sha256': sha(archive_path),
               'archive_path': str(archive_path), 'single_case_controller': str(HERE / 'run.py'),
               'maximum_image_jobs_per_case': 2, 'maximum_font_floor_relaxation': .1,
               'manual_per_case_edits': False, 'uploaded_instructions_executed': False,
               'reuse_generated_from': str(Path(reuse_generated_from).resolve()) if reuse_generated_from else None}
    if reuse_generated_from and read(Path(reuse_generated_from) / 'batch_manifest.json')['archive_sha256'] != request['archive_sha256']:
        raise ValueError('Cached generation archive differs from this batch upload.')
    existing = output / 'batch_manifest.json'
    if existing.exists():
        saved = read(existing)
        if any(saved.get(k) != value for k, value in request.items()):
            raise ValueError('Batch input changed; earlier outputs are preserved.')
        for case in saved['cases']:
            if sha(output / case['input_path']) != case['input_sha256']:
                raise ValueError('Prepared packet changed; earlier outputs are preserved.')
        return saved
    output.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        if len(entries) > intake.MAX_MEMBERS:
            raise ValueError('Batch contains too many archive entries.')
        files = {}; total = 0
        for entry in entries:
            if entry.is_dir(): continue
            relative = intake._safe_member(getattr(entry, 'orig_filename', entry.filename))
            if '__MACOSX' in relative.parts or relative.name == '.DS_Store' or relative.name.startswith('._'):
                continue
            if stat.S_ISLNK(entry.external_attr >> 16): raise ValueError('Archive symlinks are unsupported.')
            key = relative.as_posix().casefold()
            if key in files: raise ValueError('Duplicate archive paths are unsupported.')
            total += entry.file_size
            if entry.file_size > intake.MAX_UPLOAD_BYTES or total > intake.MAX_UNCOMPRESSED_BYTES:
                raise ValueError('Batch expanded size exceeds the existing intake limit.')
            files[key] = (relative, entry)
        groups = {}
        for relative, entry in files.values():
            if relative.suffix.lower() != '.svg': continue
            root = SafeET.fromstring(archive.read(entry))
            if root.tag.rsplit('}', 1)[-1] != 'svg': raise ValueError('Invalid SVG root in batch.')
            if not any(node.tag.rsplit('}', 1)[-1] == 'metadata' and node.get('id') == 'riskscribe-manifest'
                       for node in root) and not any(node.get('id') in {'renderer-owned-content', 'native-verified-content'}
                                                    for node in root.iter()):
                raise ValueError('Every batch SVG must carry a supported native content contract.')
            if relative.parent in groups: raise ValueError('Multiple infographics in one case directory are ambiguous.')
            groups[relative.parent] = relative
        if not groups: raise ValueError('No verified infographic packets were found.')
        cases = []; seen_ids = set()
        for index, (parent, source) in enumerate(sorted(groups.items(), key=lambda item: item[0].as_posix()), 1):
            case_id = re.sub(r'[^A-Za-z0-9_-]+', '_', parent.name).strip('_') or f'case_{index:03d}'
            if case_id.casefold() in seen_ids: raise ValueError('Case directory names are ambiguous.')
            seen_ids.add(case_id.casefold())
            packet_path = output / 'inputs' / (case_id + '.zip'); packet_path.parent.mkdir(exist_ok=True)
            members = [(relative, entry) for relative, entry in files.values() if relative.is_relative_to(parent)]
            if any(relative.suffix.lower() not in intake.ALLOWED_SUFFIXES for relative, _ in members):
                raise ValueError('A case directory contains unsupported assets.')
            with zipfile.ZipFile(packet_path, 'w', zipfile.ZIP_DEFLATED) as packet:
                for relative, entry in sorted(members, key=lambda item: item[0].as_posix()):
                    name = (PurePosixPath(case_id) / relative.relative_to(parent)).as_posix()
                    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)); info.compress_type = zipfile.ZIP_DEFLATED
                    packet.writestr(info, archive.read(entry))
            case = {'case_id': case_id, 'input_path': packet_path.relative_to(output).as_posix(),
                          'input_sha256': sha(packet_path), 'archive_source': source.as_posix(),
                          'source_svg_sha256': hashlib.sha256(archive.read(files[source.as_posix().casefold()][1])).hexdigest(),
                          'source_bytes_rewritten': False}
            if reuse_generated_from:
                reused = reusable_generation(reuse_generated_from, case)
                if reused: case['generation_reuse'] = reused
            cases.append(case)
    request.update(created_at=now(), case_count=len(cases), cases=cases,
                   excluded_batch_material='Batch index/summary and Mac resource metadata are not model instructions or case assets.')
    write(existing, request)
    return request

def freeze_runtime(output):
    paths = list(HERE.glob('*.py')) + list((HERE.parent / 'generalized_template_fit').glob('*.py'))
    paths += [HERE / 'web/index.html', HERE.parent / 'generalized_template_fit/standard_policy.json',
              WORKSPACE / 'engine/outputs/template_fit_no_style_01/template_prompt.txt',
              Path.home() / '.codex/skills/.system/imagegen/scripts/image_gen.py']
    files = {str(p.resolve()): sha(p) for p in paths if p.is_file() and not p.name.startswith('test_')
             and p.name not in {'batch.py', 'batch_gallery.py'}}
    target = output / 'runtime_freeze.json'
    if target.exists():
        saved = read(target)
        if saved['files'] != files: raise ValueError('Runtime changed since this batch began; previous jobs are preserved.')
        return saved
    result = {'captured_at': now(), 'files': files, 'scope': 'Before all model calls in this batch.'}
    write(target, result); return result

def invoke(case, output, capacity_only):
    folder = output / 'cases' / case['case_id']; folder.mkdir(parents=True, exist_ok=True)
    status_path = folder / 'status.json'
    if status_path.exists():
        previous = read(status_path)
        if previous['status'] in {'completed', 'failed', 'unsupported'}: return previous
        if capacity_only and previous['status'] == 'preflight_ready': return previous
    command = [sys.executable, str(HERE / 'run.py'), '--input', str(output / case['input_path']), '--output', str(folder)]
    command.append('--capacity-only' if capacity_only else '--allow-paid')
    reused = case.get('generation_reuse')
    if reused:
        for source, digest in reused['original_generation_files'].items():
            if sha(source) != digest: raise ValueError('Original cached generation receipts changed.')
        write(folder / 'generation_reuse.json', reused)
        # Copy exact prompt/receipt bytes for disclosure. They are not executed
        # as fresh calls; run.py explicitly labels these jobs artwork_replay.
        destination = folder / 'reused_generation'; destination.mkdir(exist_ok=True)
        for source in reused['original_generation_files']:
            source = Path(source)
            relative = source.relative_to(Path(reused['source_case']))
            target = destination / relative; target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and sha(target) != sha(source): raise ValueError('Cached generation disclosure changed.')
            if not target.exists(): shutil.copyfile(source, target)
        for artwork in reused['artworks_in_original_attempt_order']:
            if sha(artwork['path']) != artwork['sha256']: raise ValueError('Cached artwork changed before fitting.')
            command.extend(['--artwork', artwork['path']])
    environment = dict(os.environ)
    for key in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'): environment[key] = '1'
    log = folder / ('preflight.log' if capacity_only else 'execution.log')
    with log.open('a', encoding='utf-8') as stream:
        result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, env=environment)
    if status_path.exists(): return read(status_path)
    failure = {'status': 'failed', 'stage': 'controller_process', 'message': 'The controller exited without a status receipt.',
               'returncode': result.returncode, 'final_exported': False}
    write(status_path, failure); write(folder / 'report.json', failure)
    return failure

def snapshot(output, manifest, *, terminal=False):
    rows = []; counts = {}
    for case in manifest['cases']:
        folder = output / 'cases' / case['case_id']; path = folder / 'status.json'
        status = read(path) if path.exists() else {'status': 'queued', 'stage': 'queued'}
        state = status['status']; counts[state] = counts.get(state, 0) + 1
        rows.append({'case_id': case['case_id'], 'status': state, 'stage': status.get('stage'),
                     'message': status.get('message'), 'attempt': status.get('attempt', 0),
                     'final_exported': status.get('final_exported', False),
                     'report': (folder / 'report.json').relative_to(output).as_posix()})
    summary = {'schema': 'riskscribe.automatic_batch_status.v1', 'updated_at': now(), 'terminal': terminal,
               'case_count': len(rows), 'counts': counts, 'cases': rows, 'manual_per_case_edits': False}
    write(output / 'batch_summary.json', summary)
    print(json.dumps({'time': summary['updated_at'], 'counts': counts}), flush=True)
    return summary

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path); parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--workers', type=int, default=3, choices=(1, 2, 3))
    parser.add_argument('--allow-paid', action='store_true')
    parser.add_argument('--reuse-generated-from', type=Path,
                        help='Refit all hash-matching saved paintings in original attempt order; no duplicate paid calls.')
    args = parser.parse_args(argv); output = args.output.resolve()
    manifest = prepare_batch(args.input, output, args.reuse_generated_from); freeze = freeze_runtime(output)
    snapshot(output, manifest)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(invoke, case, output, True): case for case in manifest['cases']}
        for future in as_completed(futures): future.result(); snapshot(output, manifest)
    if args.allow_paid:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(invoke, case, output, False): case for case in manifest['cases']}
            for future in as_completed(futures): future.result(); snapshot(output, manifest)
    integrity = {name: Path(name).is_file() and sha(name) == digest for name, digest in freeze['files'].items()}
    write(output / 'runtime_integrity.json', {'status': 'passed' if all(integrity.values()) else 'failed', 'files': integrity})
    summary = snapshot(output, manifest, terminal=True)
    try:
        from batch_gallery import build_gallery
        print(json.dumps({'deliverables': build_gallery(output)}, default=str), flush=True)
    except ImportError:
        pass
    return 0 if all(row['status'] in {'completed', 'preflight_ready'} for row in summary['cases']) else 2

if __name__ == '__main__': raise SystemExit(main())
