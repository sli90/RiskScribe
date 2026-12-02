"""Normalize verified SVG packets without substituting their layout authority.

Saved native owners/data-component IDs are accepted alongside renderer owners.
Canonical field contracts are recovered only through explicit files or recorded
provenance links, never by searching for a topic or guessing a chart subtype.
"""
from copy import deepcopy
from collections import Counter
from pathlib import Path
import json
import re
import shutil

import engine as e

WORKSPACE = Path(__file__).resolve().parents[3]


def _path(value, base=None):
    path = Path(value)
    return path.resolve() if path.is_absolute() else ((base or WORKSPACE) / path).resolve()


def _words(root):
    return [e.norm(' '.join(node.itertext())) for node in root.iter() if e.tag(node) == 'text']


def _targets(binding):
    payload = binding.get('content_payload')
    return payload.get('source_targets', []) if isinstance(payload, dict) else []


def _provenance_folders(source, registry, contract=None, archive=None):
    folders = [source.parent, registry.parent]
    contracts = []
    if contract:
        contracts.append(_path(contract))
    adjacent = source.with_name('source_contract.json')
    if adjacent.exists():
        contracts.append(adjacent)
    # Input extraction receipts link a portable bundle back to the source
    # contract that owns its original renderer encoding and style audits.
    for parent in (source.parent, source.parent.parent):
        manifest = parent / 'INPUT_MANIFEST.json'
        if not manifest.exists():
            continue
        for case in e.read(manifest).get('cases', []):
            candidate = case.get('input_svg')
            if not candidate or _path(candidate, parent) != source:
                continue
            bundled = case.get('source_bundle_svg')
            if not bundled:
                continue
            bundled = _path(bundled, parent)
            folders.append(bundled.parent)
            metadata = bundled.with_name('layout_metadata.json')
            if metadata.exists():
                origin = e.read(metadata).get('source_svg')
                if origin:
                    origin = _path(origin)
                    folders.append(origin.parent)
                    linked = origin.with_name('source_contract.json')
                    if linked.exists():
                        contracts.append(linked)
    for path in list(dict.fromkeys(contracts)):
        data = e.read(path)
        for key in ('source', 'registry'):
            if data.get(key):
                folders.append(_path(data[key], path.parent).parent)
    if archive:
        folders.insert(0, _path(archive))
    return list(dict.fromkeys(folders)), list(dict.fromkeys(contracts))


def _choose_archive(folders, registry, chart_ids):
    valid = []
    targets = registry.get('data_targets', {})
    for folder in folders:
        manifest, style = folder / 'render_manifest.json', folder / 'llm_decoration_plan.json'
        if not manifest.exists() or not style.exists():
            continue
        audits = [row for row in e.read(manifest).get('visualization_audit', [])
                  if row.get('binding_id') in chart_ids]
        if not audits:
            continue
        if any(row.get('target_id') not in targets or
               row.get('record_count') != len(targets[row['target_id']].get('records', []))
               for row in audits):
            continue
        adjacent = folder / 'immutable_registry.json'
        if adjacent.exists():
            old = e.read(adjacent).get('data_targets', {})
            if any(e.canonical(old.get(row['target_id'], {}).get('records', [])) !=
                   e.canonical(targets[row['target_id']].get('records', [])) for row in audits):
                continue
        signature = e.canonical([{key: row.get(key) for key in
            ('binding_id', 'renderer', 'target_id', 'record_count', 'x_field', 'value_field', 'group_field', 'size_field')}
            for row in audits])
        valid.append((folder, signature))
    if not valid:
        return None
    if len({signature for _, signature in valid}) != 1:
        raise ValueError('Multiple archived chart encodings match; supply an explicit unambiguous encoding archive.')
    return valid[0][0]


def _attach_chart_contracts(source, reg):
    bindings = {row['binding_id']: row for row in reg.get('content_bindings', [])}
    for component in source.components:
        if not component.chart:
            continue
        chart = component.chart
        if not chart['records']:
            raise ValueError('A selected chart has no canonical target records: ' + component.id)
        if chart['kind'] in ('line', 'bubble') and not chart.get('reflow_context'):
            raise ValueError('Canonical ' + chart['kind'] + ' reflow requires its explicit archived encoding contract.')
        if chart['kind'] == 'treemap':
            from chart_reflow import charts
            chart.update(value_field=charts.value_key(chart['records'], 'treemap'),
                         label_field=charts.label_key(chart['records']))
        chart['binding'] = deepcopy(bindings[component.id])
        chart['source_record_count'] = len(chart['records'])
    return source


def adapt_source(source_svg, registry, output_dir, *, scaffold=None,
                 source_contract=None, raw_layout=None, encoding_archive=None):
    """Return ``(engine.Source, audit)`` and write a reloadable native packet.

    An explicit scaffold (or a scaffold named by the source contract) supplies
    raw selected-region anchors. Otherwise the actual SVG's occupied geometry
    remains the sole placement authority, even when a raw layout is referenced.
    """
    source_svg, registry = _path(source_svg), _path(registry)
    output = _path(output_dir)
    if output.exists():
        raise FileExistsError('Source adaptation requires a new output directory.')
    root = e.SafeET.fromstring(source_svg.read_bytes())
    for node in root.iter():
        if e.tag(node) in ('script', 'foreignObject', 'use', 'animate', 'set'):
            raise ValueError('Active SVG is not a native information input.')
        if e.tag(node) == 'style' and re.search(r'@import|url\(', node.text or '', re.I):
            raise ValueError('External SVG stylesheet is not supported.')
        for key, value in node.attrib.items():
            if key.lower().startswith('on'):
                raise ValueError('SVG event handlers are not supported.')
            if key.split('}')[-1] == 'href' and not (value.startswith('#') or
                    re.match(r'^data:image/(png|jpeg|webp);base64,', value)):
                raise ValueError('External SVG resources are not supported.')
    owners = [node for node in root.iter() if node.get('id') in
              ('renderer-owned-content', 'native-verified-content')]
    if len(owners) != 1:
        raise ValueError('One verified/native renderer-owned information layer is required.')
    owner = owners[0]
    if _words(root) != _words(owner):
        raise ValueError('Visible SVG text exists outside the native owner; bind it before adaptation.')
    original_words = _words(owner)
    original_images = [e.raw(node) for node in owner.iter() if e.tag(node) == 'image']
    parents = {child: parent for parent in root.iter() for child in parent}
    external_assets = []
    for node in root.iter():
        if node.get('data-generated-asset') != 'layoutbank-image-slot':
            continue
        ancestor = parents.get(node)
        while ancestor is not None and ancestor is not owner:
            ancestor = parents.get(ancestor)
        if ancestor is owner:
            continue
        external_assets.append(node)
        original_images.extend(e.raw(image) for image in node.iter() if e.tag(image) == 'image')
    reg = e.read(registry)
    bindings = {row['binding_id']: row for row in reg.get('content_bindings', [])}
    if len(bindings) != len(reg.get('content_bindings', [])):
        raise ValueError('Canonical binding IDs must be unique.')
    folders, contracts = _provenance_folders(source_svg, registry, source_contract, encoding_archive)
    normalized = e.el('svg', dict(root.attrib))
    for node in root:
        if e.tag(node) in ('defs', 'style', 'metadata', 'title', 'desc'):
            normalized.append(deepcopy(node))
    new_owner = e.el('g', {'id': 'renderer-owned-content'})
    normalized.append(new_owner)
    identities, excluded = [], []
    for index, child in enumerate(owner):
        if e.tag(child) in ('defs', 'style', 'metadata', 'title', 'desc'):
            new_owner.append(deepcopy(child))
            continue
        charts = [node for node in child.iter() if node.get('data-chart')]
        identity = child.get('data-binding-id') or child.get('data-component')
        if identity not in bindings:
            matches = []
            if charts:
                target = charts[0].get('data-target')
                matches = [key for key, row in bindings.items() if target in _targets(row)]
            else:
                text = e.norm(' '.join(_words(child)))
                matches = [key for key, row in bindings.items() if isinstance(row.get('content_payload'), str)
                           and e.norm(row['content_payload']) == text]
            if len(matches) != 1:
                raise ValueError('Native component has no unique canonical binding: ' + str(identity or index))
            identity = matches[0]
        if identity in identities:
            raise ValueError('Two native components resolve to the same canonical binding.')
        identities.append(identity)
        # engine.isolate preserves the complete original ancestor transforms.
        isolated = e.isolate(root, owner, child)
        group = e.el('g', {'data-binding-id': identity, 'data-component': identity})
        group.append(isolated)
        binding = bindings[identity]
        informative_media = binding.get('block_type') in ('media', 'image', 'map')
        if not charts and not informative_media:
            def strip_ornaments(parent):
                for node in list(parent):
                    if e.tag(node) in ('defs', 'style', 'clipPath', 'mask', 'pattern', 'marker'):
                        continue
                    if e.tag(node) in ('path', 'rect', 'line', 'circle', 'ellipse', 'polygon', 'polyline'):
                        if node.get('data-record-index') is not None or node.get('data-observation-index') is not None:
                            raise ValueError('Quantitative marks occur in a nonchart binding.')
                        parent.remove(node)
                        excluded.append(dict(binding_id=identity, tag=e.tag(node), reason='Unbound ornament in a canonical text binding.'))
                    else:
                        strip_ornaments(node)
            strip_ornaments(group)
        new_owner.append(group)
    for asset in external_assets:
        # Only explicitly informative selected-layout slots are retained. An
        # unmarked old page/background image is not a new native component.
        normalized.append(e.isolate(root, parents.get(asset, root), asset))
    if _words(new_owner) != original_words:
        raise AssertionError('Source adaptation changed words or reading order.')
    if Counter(e.raw(node) for node in normalized.iter() if e.tag(node) == 'image') != Counter(original_images):
        raise AssertionError('Source adaptation changed an informative native image.')
    chart_ids = {identity for identity in identities if bindings[identity].get('block_type') == 'chart'}
    archive = _choose_archive(folders, reg, chart_ids)
    resolved_scaffold = _path(scaffold) if scaffold else None
    if resolved_scaffold is None:
        for contract in contracts:
            value = e.read(contract).get('scaffold')
            if value and _path(value, contract.parent).exists():
                resolved_scaffold = _path(value, contract.parent)
                break
    if resolved_scaffold is None:
        candidates = [folder / 'step5_scaffold_binding.json' for folder in folders]
        resolved_scaffold = next((path for path in candidates if path.exists()), None)
    output.mkdir(parents=True)
    (output / 'source.svg').write_bytes(e.raw(normalized))
    shutil.copy2(registry, output / 'immutable_registry.json')
    if archive:
        for name in ('render_manifest.json', 'llm_decoration_plan.json'):
            shutil.copy2(archive / name, output / name)
    if resolved_scaffold:
        shutil.copy2(resolved_scaffold, output / 'step5_scaffold_binding.json')
    source = e.load_source(output / 'source.svg', output / 'immutable_registry.json',
                           output / 'step5_scaffold_binding.json' if resolved_scaffold else None)
    loaded_words = [paragraph['text'] for component in source.components for paragraph in component.paragraphs]
    if loaded_words != original_words:
        raise ValueError('Native loading omitted or reordered source wording, including invisible required components.')
    if Counter(e.raw(node) for component in source.components for node in component.native.iter()
               if e.tag(node) == 'image') != Counter(original_images):
        raise ValueError('Native loading omitted an explicitly informative source image.')
    _attach_chart_contracts(source, reg)
    draft = any('draft' in str(row.get('provenance_class', '')).lower() or
                'requirement_derived' in str(row.get('provenance_class', '')).lower()
                for row in bindings.values())
    audit = dict(schema='riskscribe.verified_source_adapter.v1', input_source=str(source_svg),
        adapter_implementation_sha256=e.sha(Path(__file__).read_bytes()),
        input_source_sha256=e.sha(source_svg.read_bytes()), input_registry=str(registry),
        input_registry_sha256=e.sha(registry.read_bytes()), source=str(source.path),
        source_sha256=source.digest, registry=str(output / 'immutable_registry.json'),
        registry_sha256=source.registry_hash, all_words_and_reading_order_preserved=True,
        informative_images_preserved=True, canonical_record_payloads_unchanged=True,
        external_informative_layout_slots_retained=len(external_assets),
        informative_image_payload_sha256=[e.sha(payload) for payload in original_images],
        excluded_text_ornaments=excluded, selected_encoding_archive=str(archive) if archive else None,
        encoding_archive_hashes={name: e.sha((output / name).read_bytes())
            for name in ('render_manifest.json', 'llm_decoration_plan.json') if archive},
        source_contract_links=[str(path) for path in contracts],
        scaffold=str(resolved_scaffold) if resolved_scaffold else None,
        scaffold_sha256=source.scaffold_hash,
        geometry_authority='raw selected Step 5 binding regions' if resolved_scaffold else
                           'actual supplied SVG occupied regions; not raw LayoutBank equality',
        raw_layout_reference=str(_path(raw_layout)) if raw_layout else None,
        raw_layout_equals_occupied_geometry_claimed=False, contains_unreviewed_requirement_draft=draft,
        canvas=[source.width, source.height], components=[dict(id=c.id, role=c.role,
            actual_native_box=c.native_box, placement_anchor_box=c.box,
            chart_kind=c.chart['kind'] if c.chart else None,
            canonical_record_count=len(c.chart['records']) if c.chart else 0) for c in source.components])
    e.write(output / 'SOURCE_ADAPTER.json', audit)
    return source, audit


def reload_source(output_dir):
    """Reload only the verified local packet, without rewriting or remote work."""
    folder = _path(output_dir)
    audit = e.read(folder / 'SOURCE_ADAPTER.json')
    source, registry = folder / 'source.svg', folder / 'immutable_registry.json'
    expected = {'source.svg': audit['source_sha256'],
                'immutable_registry.json': audit['registry_sha256']}
    expected.update(audit.get('encoding_archive_hashes', {}))
    if audit.get('selected_encoding_archive') and not audit.get('encoding_archive_hashes'):
        raise ValueError('The saved packet lacks verified local encoding-archive hashes.')
    scaffold = folder / 'step5_scaffold_binding.json' if audit.get('scaffold_sha256') else None
    if scaffold:
        expected[scaffold.name] = audit['scaffold_sha256']
    for name, digest in expected.items():
        path = folder / name
        if not path.is_file() or e.sha(path.read_bytes()) != digest:
            raise ValueError('Verified source packet changed or is incomplete: ' + name)
    loaded = e.load_source(source, registry, scaffold)
    if [paragraph['text'] for component in loaded.components for paragraph in component.paragraphs] != _words(e.SafeET.parse(source).getroot()):
        raise ValueError('Reloading omitted or reordered verified native source wording.')
    return _attach_chart_contracts(loaded, e.read(registry))
