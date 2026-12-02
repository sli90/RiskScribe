"""Local verified-SVG intake using the evaluated native packet adapter."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def inputs(path):
    path = Path(path).resolve()
    if path.is_file():
        return [path]
    if path.is_dir():
        result = sorted(p for p in path.iterdir() if p.is_file() and p.suffix.lower() in {'.zip', '.svg'})
        if result:
            return result
    raise ValueError('Choose a verified SVG/packet ZIP, or a directory of separate verified packets.')


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    import sys
    sys.modules[name] = module; spec.loader.exec_module(module)
    return module


def prepare(r, package, output, paths):
    """Measure unchanged native content; prepare no art and make no API call."""
    package, output = Path(package), Path(output)
    p = r.p()
    adapter = load('_isolated_verified_upload_intake', package / 'engine/experiments/automatic_decoration/intake.py')
    native = r.modules()['route']._frozen_modules()['native']
    infos = []
    for number, path in enumerate(paths, 1):
        slug = re.sub(r'[^A-Za-z0-9_.-]+', '_', path.stem).strip('._') or f'input_{number:03d}'
        source_folder = output / 'source_packets' / f'{number:03d}_{slug}'
        receipt = adapter.ingest(path, source_folder / 'upload')
        if receipt['route'] != 'layoutbank_manifest':
            raise ValueError('This evaluated pipeline requires the verified embedded LayoutBank content/layout manifest. '
                             'An unannotated SVG cannot supply missing canonical chart records.')
        prepared_dir = source_folder / 'prepared'
        completion = source_folder / 'intake_complete.json'
        if completion.is_file():
            info = read(completion)
            if sha(receipt['source_svg']) != info['original_source_svg_sha256']:
                raise ValueError('Saved input differs; use a new output directory.')
            cache = info['original_cache']
            if sha(cache['source_svg']) != cache['source_svg_sha256']:
                raise ValueError('A prepared canonical SVG changed.')
        else:
            native.prepare_packet(receipt['source_svg'], prepared_dir, receipt['layout_path'])
            manifest = read(prepared_dir / 'canonical_manifest.json')
            case_id = manifest.get('case_id')
            if not isinstance(case_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,119}', case_id):
                raise ValueError('The canonical manifest must contain a safe, nonempty case_id.')
            if case_id in {x['case_id'] for x in infos}:
                raise ValueError('Duplicate canonical case_id: ' + case_id)
            source_svg = prepared_dir / 'inputs/infographic.svg'
            from defusedxml import ElementTree as ET
            tree = ET.parse(source_svg).getroot()
            embedded = next(node for node in tree if node.tag.rsplit('}', 1)[-1] == 'metadata'
                            and node.get('id') == 'riskscribe-manifest')
            packet = json.loads(embedded.text)
            direction = source_folder / 'geometry_only_direction.json'
            p.write(direction, dict(schema='riskscribe.geometry_only_direction.v1', palette={},
                geometry_preparation_only=True, model_art_direction_generated=False,
                not_an_artwork_brief=True, canonical_authority='current uploaded SVG only', api_calls=0))
            routing = r.modules()['router'].inspect_prepared(prepared_dir, case_id)
            cache = dict(case_id=case_id, input_path=str(path), input_sha256=sha(path),
                prepared_dir=str(prepared_dir.resolve()), source_svg=str(source_svg.resolve()),
                source_svg_sha256=sha(source_svg), source_case=str(source_folder.resolve()),
                canonical_content_hash=packet['content_hash'],
                art_direction_path=str(direction.resolve()), art_direction_sha256=sha(direction),
                canvas=[manifest['canvas']['width'], manifest['canvas']['height']],
                original_generation_only=False, old_artwork_reused=False,
                baseline_status='new_uploaded_canonical_packet_prepared')
            info = dict(schema='riskscribe.isolated.input.v1', case_id=case_id, route=routing['route'],
                routing=routing, original_cache=cache, original_source_svg_sha256=sha(source_svg),
                input_sha256=sha(path), original_input=str(path), api_calls=0)
            p.write(completion, info)
        if info['case_id'] in {x['case_id'] for x in infos}:
            raise ValueError('Duplicate canonical case_id: ' + info['case_id'])
        case = info['case_id']
        p.write(output / 'inputs' / case / 'case_info.json', info)
        result = r.cpu('prepare', dict(cache=deepcopy(cache)), output / 'prepared_inputs' / case)
        if result['route']['route'] != info['route']:
            raise ValueError('The deterministic input routing changed.')
        preview = output / 'originals' / (case + '.png'); preview.parent.mkdir(parents=True, exist_ok=True)
        if not preview.is_file():
            shutil.copyfile(result['blueprint'], preview)
        infos.append(info)
        r.emit(dict(event='input_prepared', case=case, route=info['route'], model_calls=0))
    p.write(output / 'prepared_input_hashes.json', {
        str((output / 'inputs' / info['case_id'] / 'case_info.json').resolve()):
        sha(output / 'inputs' / info['case_id'] / 'case_info.json') for info in infos})
    p.write(output / 'PREPARATION.json', dict(prepared=True, cases=len(infos), model_calls=0,
        actual_informative_blueprints=True, native_source_bytes_unchanged=True))
    return infos
