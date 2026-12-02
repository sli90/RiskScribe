"""Bounded upload intake and format selection; uploaded files are data only."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import zipfile

from defusedxml import ElementTree as SafeET

MAX_UPLOAD_BYTES=64*1024*1024
MAX_UNCOMPRESSED_BYTES=128*1024*1024
MAX_MEMBERS=512
ALLOWED_SUFFIXES={'.svg','.json','.png','.jpg','.jpeg','.webp','.txt','.md'}

class InputError(ValueError):
    def __init__(self,code,message):super().__init__(message);self.code=code

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def _tag(node):return node.tag.rsplit('}',1)[-1]

def _safe_member(name):
    name=name.replace('\\','/') if '\\' not in name else ''
    p=PurePosixPath(name)
    if not name or p.is_absolute() or '..' in p.parts or any(':' in part or '\x00' in part for part in p.parts):
        raise InputError('unsafe_archive','The archive contains an unsafe path.')
    return p

def _write_immutable(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists() and path.read_bytes()!=data:
        raise InputError('input_changed','Saved input bytes changed; earlier files were preserved.')
    if not path.exists():path.write_bytes(data)

def _parse(path):
    try:return SafeET.fromstring(Path(path).read_bytes())
    except Exception as error:raise InputError('invalid_svg','The uploaded SVG could not be parsed safely.') from error

def identify(source):
    root=_parse(source)
    if _tag(root)!='svg':raise InputError('invalid_svg','The source is not an SVG infographic.')
    manifest=[n for n in root if _tag(n)=='metadata' and n.get('id')=='riskscribe-manifest']
    if len(manifest)==1:
        try:packet=json.loads(manifest[0].text or '')
        except ValueError as error:raise InputError('invalid_manifest','Embedded verified-content metadata is invalid JSON.') from error
        if not isinstance(packet,dict) or not all(k in packet for k in ('manifest','layout','content_hash')):
            raise InputError('incomplete_manifest','The SVG metadata lacks verified content or layout geometry.')
        return 'layoutbank_manifest'
    if any(n.get('id') in {'renderer-owned-content','native-verified-content'} for n in root.iter()):
        return 'verified_native'
    return None

def ingest(input_path,output_dir,registry=None,scaffold=None):
    """Copy a complete upload, select one source, and report the adapter route.

    No archive code or documentation is executed. Ambiguous/missing content is
    rejected before any remote model call rather than resolved by guessing.
    """
    source_input=Path(input_path).resolve();out=Path(output_dir).resolve()
    if not source_input.is_file():raise InputError('missing_upload','The uploaded file does not exist.')
    if source_input.stat().st_size>MAX_UPLOAD_BYTES:raise InputError('upload_too_large','Upload exceeds the 64 MiB limit.')
    out.mkdir(parents=True,exist_ok=True);assets=out/'assets';assets.mkdir(exist_ok=True)
    uploaded=[]
    if source_input.suffix.lower()=='.zip':
        try:
            with zipfile.ZipFile(source_input) as archive:
                members=archive.infolist()
                if len(members)>MAX_MEMBERS:raise InputError('archive_too_large','The archive has too many files.')
                total=0;seen=set()
                for entry in members:
                    if entry.is_dir():continue
                    path=_safe_member(getattr(entry,'orig_filename',entry.filename))
                    if '__MACOSX' in path.parts or path.name=='.DS_Store' or path.name.startswith('._'):continue
                    if stat.S_ISLNK(entry.external_attr>>16):raise InputError('unsafe_archive','Archive symlinks are not allowed.')
                    key=path.as_posix().casefold()
                    if key in seen:raise InputError('duplicate_asset','The archive contains duplicate asset paths.')
                    seen.add(key);total+=entry.file_size
                    if entry.file_size>MAX_UPLOAD_BYTES or total>MAX_UNCOMPRESSED_BYTES:
                        raise InputError('archive_too_large','The uncompressed archive exceeds its size limit.')
                    if path.suffix.lower() not in ALLOWED_SUFFIXES:
                        raise InputError('unsupported_asset','The archive contains unsupported files; upload infographic assets only.')
                    destination=assets.joinpath(*path.parts).resolve()
                    if not destination.is_relative_to(assets):raise InputError('unsafe_archive','Archive path leaves the input directory.')
                    _write_immutable(destination,archive.read(entry));uploaded.append(destination)
        except (zipfile.BadZipFile,RuntimeError,NotImplementedError) as error:
            raise InputError('invalid_archive','The ZIP is invalid, encrypted or uses unsupported compression.') from error
    elif source_input.suffix.lower()=='.svg':
        destination=assets/source_input.name
        _write_immutable(destination,source_input.read_bytes());uploaded.append(destination)
    else:raise InputError('unsupported_upload','Upload a LayoutBank ZIP or a verified SVG with embedded content metadata.')
    candidates=[]
    for path in uploaded:
        if path.suffix.lower()!='.svg':continue
        route=identify(path)
        if route:candidates.append((path,route))
    embedded=[row for row in candidates if row[1]=='layoutbank_manifest']
    if embedded:candidates=embedded
    if len(candidates)!=1:
        if not candidates:raise InputError('missing_verified_content','No verified infographic was found. Include the SVG with its embedded manifest, or the native SVG and canonical registry in one ZIP.')
        raise InputError('ambiguous_upload','The archive contains multiple infographics. Upload one case per run.')
    source,route=candidates[0]
    registry_path=scaffold_path=None
    if route=='verified_native':
        if registry is not None:
            registry=Path(registry).resolve()
            registry_path=assets/'immutable_registry.json';_write_immutable(registry_path,registry.read_bytes())
        else:
            matches=[p for p in uploaded if p.name=='immutable_registry.json']
            adjacent=source.with_name('immutable_registry.json')
            if adjacent in matches:matches=[adjacent]
            if len(matches)!=1:raise InputError('missing_registry','This native SVG requires one canonical immutable_registry.json in the upload ZIP.')
            registry_path=matches[0]
        if scaffold is not None:
            scaffold=Path(scaffold).resolve();scaffold_path=assets/'step5_scaffold_binding.json';_write_immutable(scaffold_path,scaffold.read_bytes())
        else:
            matches=[p for p in uploaded if p.name=='step5_scaffold_binding.json']
            if len(matches)==1:scaffold_path=matches[0]
    layout=source.with_name('layout.json')
    receipt=dict(schema='riskscribe.automatic_intake.v1',input_path=str(source_input),input_sha256=sha(source_input),
        route=route,source_svg=str(source),source_svg_sha256=sha(source),
        layout_path=str(layout) if layout.is_file() else None,
        registry=str(registry_path) if registry_path else None,scaffold=str(scaffold_path) if scaffold_path else None,
        assets={p.relative_to(out).as_posix():sha(p) for p in uploaded},uploaded_instructions_executed=False)
    target=out/'input_manifest.json'
    if target.exists() and json.loads(target.read_text(encoding='utf-8'))!=receipt:
        raise InputError('input_changed','This output directory belongs to a different upload; previous results were preserved.')
    target.write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    return receipt
