"""Inspect dependencies, assets and package-local imports without API calls."""
from __future__ import annotations
import importlib
import importlib.metadata
import os
from pathlib import Path
import shutil
import sys
import tempfile

from . import intake


def check(root):
    root = Path(root).resolve()
    versions, errors, warnings = {}, [], []
    for line in (root / 'requirements.txt').read_text().splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '==' not in line:
            continue
        package, expected = line.split('==', 1)
        try:
            installed = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            installed = None
            errors.append('Missing Python dependency: ' + package)
        versions[package] = dict(expected=expected, installed=installed, exact=installed == expected)
        if installed and installed != expected:
            warnings.append(package + ' differs from the tested pin; install requirements.txt for reference parity.')
    for name in ('numpy', 'scipy', 'PIL', 'cv2', 'cairosvg', 'defusedxml', 'pydantic', 'openai', 'anthropic', 'google.genai', 'dotenv', 'psutil', 'fontTools'):
        try:
            importlib.import_module(name)
        except Exception as error:
            errors.append('Cannot import ' + name + ': ' + type(error).__name__)
    browser = next((str(path) for path in [Path(os.environ.get('CHROME_PATH') or '__missing_browser__'),
        Path('C:/Program Files/Google/Chrome/Application/chrome.exe'),
        Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'),
        Path('C:/Program Files/Microsoft/Edge/Application/msedge.exe')] if path.is_file()), None)
    tools = dict(node=shutil.which('node'), chromium=browser,
        tesseract=shutil.which('tesseract') or ('C:/Program Files/Tesseract-OCR/tesseract.exe'
            if Path('C:/Program Files/Tesseract-OCR/tesseract.exe').is_file() else None))
    for name, path in tools.items():
        if not path:
            errors.append('Missing system tool: ' + name)
    font_names = ['georgia.ttf', 'georgiab.ttf', 'segoeui.ttf', 'segoeuib.ttf', 'pala.ttf', 'palab.ttf', 'trebuc.ttf', 'trebucbd.ttf']
    fonts = {name: (Path('C:/Windows/Fonts') / name).is_file() for name in font_names}
    errors.extend('Missing measured Windows font: ' + name for name, found in fonts.items() if not found)
    asset_checks = dict(reference_prompt=(root / 'assets/prompts/template_prompt.txt').is_file(),
                        image_cli=(root / 'tools/image_gen.py').is_file())
    if not all(asset_checks.values()):
        errors.append('A required reference prompt or image CLI is missing.')
    origin = dict(passed=False)
    methodology = dict(passed=False)
    try:
        from .runtime import setup
        (root / 'outputs').mkdir(exist_ok=True)
        diagnostic = Path(tempfile.mkdtemp(prefix='doctor_', dir=root / 'outputs'))
        r = setup(root, diagnostic)
        methodology = r.contract.verify_authority()
        # Exercise the delayed chart-helper import as well as native modules.
        sys.path.insert(0, str(root / 'engine/experiments/generalized_template_fit'))
        importlib.import_module('chart_reflow')
        origin = r.isolation_audit()
        if not origin['passed']:
            errors.append('A pipeline module was loaded from an old source directory.')
        if r.p().PROFILES != intake.read(root / 'config/models.json'):
            errors.append('The model configuration differs from the preserved provider profiles.')
    except Exception as error:
        errors.append('Package runtime import failed: ' + type(error).__name__ + ': ' + str(error))
    return dict(passed=not errors, python=sys.version.split()[0], python_executable=sys.executable,
        package_root=str(root), versions=versions, tools=tools, windows_fonts=fonts, assets=asset_checks,
        import_isolation=origin, methodology=methodology, errors=errors, warnings=warnings, model_calls=0, credentials_read=False)
