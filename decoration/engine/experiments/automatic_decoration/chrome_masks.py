"""Native alpha diagnostics rendered with the final SVG's Chromium machinery.

Paint, blend modes, opacity, clips and transforms are retained. Removing a
multiply style can change offscreen antialiasing, so masks never flatten it.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET

from defusedxml.ElementTree import fromstring
import numpy as np
from PIL import Image
try:
    from .quantitative_marks import bind_quantitative
except ImportError:
    from quantitative_marks import bind_quantitative

HERE = Path(__file__).resolve().parent
BROWSER = HERE.parent / 'generalized_template_fit/native_browser.cjs'
NS = 'http://www.w3.org/2000/svg'
ET.register_namespace('', NS)
OWNERS = {'renderer-owned-content', 'native-verified-content'}
SHAPES = {'path', 'rect', 'line', 'polyline', 'polygon', 'circle', 'ellipse', 'use'}


def tag(node):
    return node.tag.rsplit('}', 1)[-1]


def sha(value):
    return hashlib.sha256(value).hexdigest()


def safe_message(value):
    value = re.sub(r'(?:sk-[A-Za-z0-9_-]{8,}|hf_[A-Za-z0-9]{8,})', '[REDACTED]', str(value))
    return re.sub(r'(https?://)[^/\s:@]+:[^/\s@]+@', r'\1[REDACTED]@', value)


def _chart_specs(root):
    result = {}
    for node in root:
        if tag(node) != 'metadata' or node.get('id') != 'riskscribe-manifest':
            continue
        packet = json.loads(node.text or '{}')
        result.update((str(row['id']), row) for row in packet.get('manifest', {}).get('content', [])
                      if row.get('kind') == 'chart' and row.get('id') is not None)
    return result


def mask_svg(root, mode):
    """Select original text or quantitative geometry; do not change its paint."""
    if mode not in {'text', 'bar'}:
        raise ValueError('Unknown alpha diagnostic mode.')
    chart_specs = _chart_specs(root)
    quantitative = set()
    for identity, chart in chart_specs.items():
        native = next((node for node in root.iter() if node.get('data-content-id') == identity), None)
        if native is None:
            native = next((node for node in root.iter() if node.get('data-component') == identity), None)
        if native is not None:
            binding = bind_quantitative(native, chart)
            if mode == 'bar' and not binding['passed']:
                raise ValueError('Unproved quantitative marks for ' + identity + ': ' + binding['reason'])
            quantitative.update(id(node) for node in binding['nodes'])
        elif mode == 'bar':
            raise ValueError('Canonical chart component is missing: ' + identity)

    def retain(node, inside=False, chart=False):
        name = tag(node)
        if name in {'metadata', 'title', 'desc'}:
            return None
        if name in {'defs', 'style'}:
            return deepcopy(node)
        if name == 'image':
            return None  # Raster media identity is checked separately.
        text = node.get('data-text') is not None or name in {'text', 'tspan'}
        if mode == 'bar' and text:
            return None
        selected = text if mode == 'text' else id(node) in quantitative
        inside = inside or selected
        if not inside and name not in {'svg', 'g', 'clipPath', 'mask'}:
            return None
        result = ET.Element(node.tag, dict(node.attrib))
        result.text, result.tail = node.text, node.tail
        for child in node:
            kept = retain(child, inside, chart)
            if kept is not None:
                result.append(kept)
        if not inside and name != 'svg' and not len(result) and node.get('id') not in OWNERS:
            return None
        return result

    result = retain(root)
    owners = [node for node in result.iter() if node.get('id') in OWNERS]
    if len(owners) != 1:
        raise ValueError('Alpha diagnostics require exactly one native owner.')
    visible = sum(tag(node) in SHAPES or tag(node) == 'text'
                  for node in owners[0].iter())
    return ET.tostring(result, encoding='utf-8'), visible


def _load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def render_outline_masks(svg_path, output_dir, *, runner=None):
    """Return text/bar alpha arrays, preserving cache integrity and old evidence.

    The historically named ``bar_alpha`` also covers frozen non-bar chart
    geometry. Text-only documents legitimately have an empty quantitative mask.
    An expected nonempty text mask with no actual ink is always an error.
    """
    svg_path, output = Path(svg_path).resolve(), Path(output_dir).resolve()
    original = svg_path.read_bytes()
    root = fromstring(original)
    width, height = int(float(root.get('width'))), int(float(root.get('height')))
    if min(width, height) <= 0 or max(width, height) > 16000 or width * height > 64_000_000:
        raise ValueError('Native alpha diagnostic canvas exceeds its memory/dimension limit.')
    selected = {mode: mask_svg(root, mode) for mode in ('text', 'bar')}
    payload = {mode: value[0] for mode, value in selected.items()}
    renderer_hash = sha(BROWSER.read_bytes())
    fingerprint = sha(payload['text'] + b'\n' + payload['bar'] + renderer_hash.encode())
    receipt_path = output / 'mask_receipt.json'
    if receipt_path.exists():
        receipt = _load(receipt_path)
        if receipt.get('mask_payload_sha256') != fingerprint:
            raise ValueError('Preserve prior alpha diagnostics; source paint/geometry or renderer changed.')
        for name, expected in receipt.get('files', {}).items():
            path = (output / name).resolve()
            if not path.is_relative_to(output) or not path.is_file() or sha(path.read_bytes()) != expected:
                raise ValueError('Cached Chromium evidence was changed or removed: ' + name)
    else:
        if output.exists() and any(output.iterdir()):
            raise ValueError('Preserve incomplete alpha evidence; use a fresh diagnostic directory.')
        output.mkdir(parents=True, exist_ok=True)
        files, measurements = {}, {}
        invoke = runner or subprocess.run
        for mode in ('text', 'bar'):
            source, count = selected[mode]
            mask_path = output / (mode + '_mask.svg')
            geometry = output / (mode + '_geometry.json')
            raster = output / (mode + '_alpha.png')
            mask_path.write_bytes(source)
            if count == 0:
                Image.new('RGBA', (width, height), (0, 0, 0, 0)).save(raster)
                geometry.write_text(json.dumps(dict(status='not_required', source_svg_sha256=sha(source))) + '\n')
                measurements[mode] = dict(status='not_required', selected_geometry=0,
                                          nonzero_alpha_pixels=0, opaque_pixels=0)
            else:
                command = ['node', '--preserve-symlinks', '--preserve-symlinks-main', str(BROWSER),
                           '--source', str(mask_path), '--output', str(geometry), '--raster', str(raster),
                           '--minimum-free', '0', '--max-dimension', '16000', '--max-svg-mb', '64']
                result = invoke(command, capture_output=True, text=True, encoding='utf-8', errors='replace',
                                timeout=180, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                log = output / (mode + '_command.log')
                log.write_text(safe_message(result.stdout + '\n' + result.stderr), encoding='utf-8')
                if result.returncode:
                    raise RuntimeError('Chromium alpha export failed; inspect ' + str(log))
                measured = _load(geometry)
                if measured.get('source_svg_sha256') != sha(source):
                    raise ValueError('The browser measured a different native SVG.')
                image = Image.open(raster).convert('RGBA')
                alpha = np.asarray(image.getchannel('A'))
                if image.size != (width, height) or not alpha.any() or alpha.min() != 0:
                    raise ValueError('Expected native ink must be nonempty on a transparent native-size canvas.')
                measurements[mode] = dict(status='passed', selected_geometry=count,
                    nonzero_alpha_pixels=int(np.count_nonzero(alpha)), opaque_pixels=int(np.count_nonzero(alpha == 255)),
                    alpha_extrema=[int(alpha.min()), int(alpha.max())], source_mask_svg_sha256=sha(source),
                    measured_svg_sha256=measured['source_svg_sha256'])
                files[log.name] = sha(log.read_bytes())
            for path in (mask_path, geometry, raster):
                files[path.name] = sha(path.read_bytes())
        receipt = dict(status='passed', source_svg=str(svg_path), source_svg_sha256=sha(original),
            mask_payload_sha256=fingerprint, canvas=[width, height], renderer_sha256=renderer_hash,
            renderer='Same isolated Chromium renderer as native SVG export',
            paint_and_compositing_preserved=True, artwork_or_final_svg_modified=False,
            alpha_only=True, remote_calls=0, measurements=measurements, files=files)
        receipt_path.write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    current = dict(receipt, requested_source_svg=str(svg_path), requested_source_svg_sha256=sha(original),
                   requested_payload_matches_cache=True)
    return dict(text_alpha=np.asarray(Image.open(output / 'text_alpha.png').convert('RGBA').getchannel('A')),
                bar_alpha=np.asarray(Image.open(output / 'bar_alpha.png').convert('RGBA').getchannel('A')),
                receipt=current)
