"""CPU-only replay of the preferred case 19 painting with its recorded policy.

No model SDK or generation backend is imported. Historical inputs, code and
results are read-only. All fitting, Chromium and contrast output is isolated.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parents[1]
EXPERIMENTS = PIPELINE / 'experiments'
OUTPUTS = PIPELINE / 'outputs'
DEFAULT_OUTPUT = OUTPUTS / 'methodology_model_comparison_preflight_20261129_v1'
OLD_CASE = OUTPUTS / 'automatic_20_cases_20261125_run03/cases/case_19'
CALIBRATION = OUTPUTS / 'adaptive_run04_calibration_20261126'
PREFERRED = OUTPUTS / 'unified_20_cases_unattended_20261127_v1/cases/case_19'
SNAPSHOT = OUTPUTS / 'unified_20_cases_unattended_20261127_v1/approved_runtime_snapshot'


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def sha(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(data)
    return result.hexdigest()


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n', encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if not output.is_relative_to(OUTPUTS.resolve()) or output in {OUTPUTS.resolve(), OLD_CASE.resolve()}:
        raise ValueError('Replay output must be an isolated pipeline output directory.')
    replay = output / 'reference_case_19_exact'
    if replay.exists():
        raise ValueError('Preserve previous replay results; use a fresh output directory.')
    output.mkdir(parents=True, exist_ok=True)
    prior_report = output / 'REFERENCE_REPLAY.json'
    if prior_report.is_file():
        archive = output / 'REFERENCE_REPLAY_initial_stronger_palette.json'
        if archive.exists():
            raise ValueError('Preserve both replay records and use a fresh output directory.')
        shutil.copyfile(prior_report, archive)
    prepared = OLD_CASE / 'prepared'
    painting = OLD_CASE / 'artwork/artwork_attempt_02.png'
    original_svg = prepared / 'inputs/infographic.svg'
    old_receipt = read(CALIBRATION / 'verified_pilot/case_19/attempt_02_floor_15_receipt.json')
    if sha(painting) != old_receipt['artwork_sha256'] or sha(original_svg) != old_receipt['source_svg_sha256']:
        raise ValueError('The recorded reference input identity no longer matches.')
    policy = read(CALIBRATION / 'CALIBRATION_INPUTS.json')['policy']
    if policy['solver_seconds'] != 45 or old_receipt['relaxation'] != .15:
        raise ValueError('The historical calibration settings do not match the reference.')
    files = [path for path in prepared.rglob('*') if path.is_file()]
    files += [painting, CALIBRATION / 'CALIBRATION_INPUTS.json',
              PREFERRED / 'final_infographic.png', PREFERRED / 'final_infographic.svg',
              PREFERRED / 'final/fit_plan.json']
    baseline = {str(path.resolve()): sha(path) for path in files}
    shared = {}
    for name in ['adaptive_native.py', 'adaptive_surface_detection.py', 'adaptive_surface_pockets.py',
                 'native_ink.py', 'raster_cache.py']:
        current = EXPERIMENTS / 'adaptive_decoration_v2' / name
        historical = SNAPSHOT / name
        if sha(current) != sha(historical):
            raise ValueError('The archived fitting source changed: ' + name)
        shared[name] = {'current': str(current), 'snapshot': str(historical), 'sha256': sha(current)}
        baseline[str(current.resolve())] = sha(current)
        baseline[str(historical.resolve())] = sha(historical)
    write(output / 'REFERENCE_REPLAY_INPUTS.json', {
        'schema': 'riskscribe.methodology.reference_replay.inputs.v1',
        'painting': str(painting), 'prepared': str(prepared), 'policy': policy,
        'font_floor_relaxation': .15, 'shared_source_identity': shared,
        'historical_quantitative_palette_target': 3.3,
        'historical_text_palette_target_sequence': [6., 9., 15.],
        'historical_input_hashes': baseline, 'model_calls': 0,
        'recorded_generation_request': str(OLD_CASE / 'artwork/image_request_attempt_02.json'),
        'separate_stages': 'This replay starts after artwork preparation and performs CPU fitting only.'})
    write(output / 'EXACT_OLD_POLICY.json', policy)
    sys.path.insert(0, str(EXPERIMENTS / 'adaptive_decoration_v2'))
    import adaptive_native as native
    import validation
    from raster_cache import exact_raster_cache
    started = time.monotonic()
    print(json.dumps({'event': 'reference_cpu_replay_started', 'case': 'case_19',
                      'relaxation': .15, 'solver_seconds': 45, 'model_calls': 0}), flush=True)
    selected = None
    independent = None
    fitted = None
    sync_receipts = []
    try:
        with exact_raster_cache(native.e) as cache:
            fitted = native.fit_artwork(painting, prepared, replay / 'fit', .15,
                                         policy=policy, allow_relaxation=True)
            if fitted.get('passed'):
                for index, target in enumerate((6., 9., 15.), 1):
                    synced = replay / f'contrast_{index:02d}'
                    # The preferred historical fit used the original validator's
                    # 3.3 quantitative headroom, not the later stronger-pigment
                    # adapter. Its independent exported-mark floor remains 3.0.
                    sync = validation.synchronize_ink(original_svg, replay / 'fit', synced, painting,
                        target_ratio=target)
                    sync_receipts.append(sync)
                    if sync.get('status') != 'passed' and sync.get('passed') is not True:
                        continue
                    independent = validation.validate_fit(synced, original_svg, painting)
                    if independent.get('passed'):
                        selected = synced
                        break
            cache_stats = cache.stats()
        unchanged = all(Path(path).is_file() and sha(path) == digest for path, digest in baseline.items())
        if not unchanged:
            raise ValueError('A historical input or fitting source changed during replay.')
        browser = read(selected / 'browser_validation.json') if selected else {}
        ocr = read(OLD_CASE / 'artwork/artwork_ocr_02.json')
        same_native_plan = None
        same_png = None
        png_different_pixels = None
        if selected:
            from PIL import Image
            import numpy as np
            old_plan = read(PREFERRED / 'final/fit_plan.json')
            new_plan = read(selected / 'fit_plan.json')
            keys = ['component_id', 'box', 'surface_box', 'scale', 'ink', 'ink_blend_mode']
            same_native_plan = ([{k:r.get(k) for k in keys} for r in old_plan]
                                == [{k:r.get(k) for k in keys} for r in new_plan])
            with Image.open(PREFERRED / 'final_infographic.png') as old_image, Image.open(selected / 'final_infographic.png') as new_image:
                a, b = np.asarray(old_image.convert('RGBA')), np.asarray(new_image.convert('RGBA'))
                same_png = bool(a.shape == b.shape and np.array_equal(a, b))
                if a.shape == b.shape:
                    png_different_pixels = int(np.any(a != b, axis=2).sum())
        passed = bool(selected and fitted.get('passed') and independent.get('passed')
                      and browser.get('passed') and ocr.get('status') == 'passed' and unchanged)
        result = {'schema': 'riskscribe.methodology.reference_replay.v1',
            'status': 'passed' if passed else 'failed', 'passed': passed,
            'case_id': 'case_19', 'recorded_at_utc': datetime.now(timezone.utc).isoformat(),
            'native_fit': fitted, 'independent_validation': independent, 'browser': browser,
            'original_ocr_reused_from_exact_painting': ocr,
            'validated_candidate_folder': str(selected) if selected else None,
            'selected_native_plan_identical_to_preferred': same_native_plan,
            'rendered_rgba_identical_to_preferred': same_png,
            'rendered_different_pixels': png_different_pixels,
            'historical_inputs_and_sources_unchanged': unchanged,
            'exact_raster_cache': cache_stats, 'elapsed_seconds': round(time.monotonic() - started, 3),
            'model_calls': 0, 'artwork_generation_calls': 0, 'artwork_repainted': False,
            'quantitative_palette_headroom': 3.3,
            'scope': 'CPU replay of the exact historical painting, source packet and calibration policy; no fresh-generation reproducibility claim.'}
        write(output / 'REFERENCE_REPLAY.json', result)
        print(json.dumps({'event': 'reference_cpu_replay_finished', 'passed': passed,
                          'same_plan': same_native_plan, 'same_pixels': same_png,
                          'elapsed_seconds': result['elapsed_seconds'], 'model_calls': 0}), flush=True)
        return 0 if passed else 1
    except Exception as exc:
        write(output / 'REFERENCE_REPLAY.json', {'status': 'exception', 'passed': False,
            'error_type': type(exc).__name__, 'error': str(exc), 'model_calls': 0,
            'historical_inputs_and_sources_unchanged': all(Path(p).is_file() and sha(p)==h for p,h in baseline.items()),
            'elapsed_seconds': round(time.monotonic()-started,3)})
        raise


if __name__ == '__main__':
    raise SystemExit(main())
