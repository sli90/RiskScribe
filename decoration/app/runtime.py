"""Package-local bindings to the evaluated decoration implementation.

This facade changes execution bindings, not fitting, model budgets or routing.
No credentials are read and no provider calls occur while setting it up.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys
import threading
from types import ModuleType
from contextlib import contextmanager

sys.dont_write_bytecode = True


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError('Cannot load isolated pipeline module: ' + str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def module_origins(package_root: Path | str) -> dict:
    """Report package code loaded into this process and reject old experiment imports."""
    root = Path(package_root).resolve()
    legacy_root = root.parent / 'Clearvis_pipeline'
    local, unexpected = {}, {}
    for name, module in tuple(sys.modules.items()):
        value = getattr(module, '__file__', None)
        if not value:
            continue
        try:
            path = Path(value).resolve()
        except (OSError, ValueError):
            continue
        if path.is_relative_to(root):
            local[name] = str(path)
        elif (path.is_relative_to(legacy_root / 'experiments') or path.is_relative_to(legacy_root / 'outputs')
              or name == 'clearvis' or name.startswith('clearvis.')):
            unexpected[name] = str(path)
    return dict(passed=not unexpected, package_root=str(root), package_modules=local,
        external_experiment_modules=unexpected)


def setup(package_root: Path | str, output: Path | str):
    """Load the isolated controller with the verified execution fixes installed."""
    root, out = Path(package_root).resolve(), Path(output).resolve()
    engine = root / 'engine'
    experiments = engine / 'experiments'
    actual = experiments / 'methodology_actual_blueprint_comparison'
    recovery = experiments / 'art_brief_recovery'
    continuation_dir = experiments / 'execution_cache_continuation'
    required = [actual / 'runner.py', recovery / 'recovery_cpu.py', recovery / 'recovery_provider.py',
                continuation_dir / 'runner.py']
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError('Isolated engine files are missing: ' + ', '.join(missing))

    # Never inherit experiment/output import paths from an earlier developer
    # session. Python's installed packages, including the chosen venv, remain.
    legacy = root.parent / 'Clearvis_pipeline'
    def permitted(entry):
        try:
            path = Path(entry or os.getcwd()).resolve()
        except (OSError, ValueError):
            return True
        return not (path.is_relative_to(legacy / 'experiments') or path.is_relative_to(legacy / 'outputs'))
    sys.path[:] = [entry for entry in sys.path if permitted(entry)]
    for path in (root, root / 'app', engine, actual):
        value = str(path)
        if value in sys.path:
            sys.path.remove(value)
        sys.path.insert(0, value)
    child_paths = [str(root / 'app'), str(engine), str(experiments / 'adaptive_decoration_v2')]
    if os.environ.get('RISKSCRIBE_OFFLINE_VERIFY'):
        child_paths.insert(0, str(root / 'tests/isolation_guard'))
    os.environ['PYTHONPATH'] = os.pathsep.join(child_paths)
    os.environ['PYTHONDONTWRITEBYTECODE'] = '1'

    r = _load('_isolated_actual_blueprint_controller', actual / 'runner.py')
    m = r.modules()
    sys.path.insert(0, str(recovery))
    proxy = _load('_isolated_creative_brief_recovery', recovery / 'recovery_provider.py')
    cpu = _load('_isolated_cpu_stage_recovery', recovery / 'recovery_cpu.py')
    continuation = _load('_isolated_cpu_cache_selection', continuation_dir / 'runner.py')
    cpu.choose_stage = continuation.choose_stage
    r.cpu = cpu.install(r, out / 'execution')
    r.p().CPU_LOCK = r.ReentrantCapacityLimiter(2)
    m['earlier'] = proxy.relaxed_earlier_proxy(m['earlier'])
    # Fresh responses need the same local palette-normalization globals as
    # the evaluated completed-response recovery. Preserve the original code
    # object and wire schema; only the existing creative validator differs.
    briefs = sys.modules['briefs']
    original_direction = m['earlier']._preserved_original_art_direction_module
    namespace = dict(original_direction.__dict__, ArtDirection=briefs.ArtDirection,
        Palette=briefs.Palette, validate_direction=briefs.validate_direction)
    m['earlier'].normalize_palette = briefs._clone_function(original_direction.normalize_palette, namespace)

    shapes = _load('_isolated_response_shapes', experiments / 'gemini_response_shape_recovery/shapes.py')
    current = threading.local()
    original_json = r.p().json_text
    def json_text(text):
        value = original_json(text)
        scope = getattr(current, 'scope', None)
        if scope:
            value, audit = shapes.normalize_with_audit(value, expected=scope['expected'])
            r.save(scope['folder'] / 'response_envelope_normalization.json', audit)
        return value
    r.p().json_text = json_text

    @contextmanager
    def response_scope(profile, expected, folder):
        previous = getattr(current, 'scope', None)
        current.scope = dict(expected=expected, folder=Path(folder)) if profile['id'] == 'gemini' else None
        try:
            yield
        finally:
            current.scope = previous

    class Providers(r.OriginalBlueprintProviders):
        def direction_a(self, profile, context, folder, *, allow_paid=False):
            with response_scope(profile, 'art_direction', folder):
                return super().direction_a(profile, context, folder, allow_paid=allow_paid)

        def direction_b_batch(self, profile, contexts, folder, *, allow_paid=False):
            with response_scope(profile, 'batch_brief', folder):
                return super().direction_b_batch(profile, contexts, folder, allow_paid=allow_paid)

    r.adapter = lambda: Providers(r.p(), m['earlier'], m['earlier_image'], m['spread'], m['prompting'])

    original_publish = r.publish
    def publish(run_root, job, result, cache, *, warning=None):
        final = result.get('final', result)
        if job.get('error') or final.get('emergency_paper_only'):
            outcome = 'execution_fallback'
        elif result.get('warning'):
            outcome = 'placement_fallback'
        elif job.get('route') == 'expanded_editorial_spread':
            outcome = 'planned_route_b'
        elif job.get('execution_contract', {}).get('seam_dispatches', 0):
            outcome = 'seam_rescue_pass'
        else:
            outcome = 'native_fit_pass'
        job['execution_outcome'] = outcome
        job['native_surface_fit_completed'] = outcome in {'native_fit_pass', 'seam_rescue_pass'}
        if result.get('warning'):
            job['retained_artwork_cpu_fallback'] = True
            job.setdefault('warnings', []).append(dict(code='native_placement_fallback', message=result['warning']))
        job.setdefault('warnings', []).extend(final.get('warnings', []))
        return original_publish(run_root, job, result, cache, warning=warning)
    r.publish = publish
    r.isolation_audit = lambda: module_origins(root)
    audit = r.isolation_audit()
    if not audit['passed']:
        raise ImportError('The isolated runtime loaded code from old experiment/output folders: ' +
                          ', '.join(audit['external_experiment_modules']))
    return r
