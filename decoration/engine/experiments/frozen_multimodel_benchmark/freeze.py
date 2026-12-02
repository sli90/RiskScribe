"""One immutable source/configuration snapshot and read-only dispatch guards.

    create_manifest(output, [
        {'path': experiment, 'patterns': ['*.py','*.ps1','*.json']},
        {'path': dependencies, 'patterns': ['*.py','*.json']},
        canonical_inputs, uploaded_zip,
    ], configuration)
    assert_frozen(output)  # before every paid dispatch and CPU stage

Verification writes nothing. A mismatch is a terminal protocol error; it is
never repaired by updating the manifest. Credentials are not collected.
"""
from __future__ import annotations
from datetime import datetime,timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import sys

DEFAULT_PACKAGES=('openai','anthropic','google-genai','httpx','numpy','scipy','pillow','cairosvg','defusedxml','psutil')
MANIFEST_NAME='freeze_manifest.json'


class FreezeMismatch(RuntimeError):
    def __init__(self,check):
        self.check=check
        fields={k:check.get(k) for k in ['manifest_digest_valid','changed_paths','missing_paths','added_paths',
            'retargeted_paths','environment_unchanged','configuration_unchanged','error_type']}
        super().__init__('Frozen benchmark inputs or runtime changed; do not dispatch: '+json.dumps(fields,separators=(',',':')))


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def _sha(path):
    result=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):result.update(chunk)
    return result.hexdigest()


def _absolute(path):return Path(os.path.abspath(path))


def collect_environment(packages=DEFAULT_PACKAGES):
    versions={}
    for package in packages:
        try:versions[package]=importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:versions[package]='not_installed'
    return {'python_executable':str(Path(sys.executable).resolve()),'python_version':sys.version,
        'platform_system':platform.system(),'platform_release':platform.release(),
        'machine':platform.machine(),'package_versions':versions}


def _spec(value):
    value=dict(value) if isinstance(value,dict) else {'path':str(value)}
    return {'path':str(_absolute(value['path'])),'patterns':list(value.get('patterns',['*'])),
        'recursive':bool(value.get('recursive',True)),
        'exclude':list(value.get('exclude',[]))}


def _inventory(specs,manifest_path):
    files={};roots={};missing=[]
    for spec in specs:
        root=Path(spec['path']);roots[str(root)]=str(root.resolve())
        if not root.exists():missing.append(str(root));continue
        paths=[root] if root.is_file() else (root.rglob('*') if spec['recursive'] else root.iterdir())
        for path in paths:
            if not path.is_file() or path==manifest_path:continue
            relative=Path(path.name) if root.is_file() else path.relative_to(root)
            if any(part in {'.git','__pycache__'} for part in relative.parts) or path.suffix=='.pyc':continue
            if not root.is_file() and not any(relative.match(pattern) for pattern in spec['patterns']):continue
            if any(relative.match(pattern) for pattern in spec['exclude']):continue
            identity=str(_absolute(path))
            files[identity]={'sha256':_sha(path),'bytes':path.stat().st_size,'resolved_path':str(path.resolve())}
    return dict(sorted(files.items())),dict(sorted(roots.items())),sorted(set(missing))


def _check_configuration(value):
    if isinstance(value,dict):
        for key,child in value.items():
            if str(key).lower() in {'api_key','credential_value','secret','password','access_token','authorization'} and child:
                raise ValueError('Do not store credential values in the frozen configuration.')
            _check_configuration(child)
    elif isinstance(value,(list,tuple)):
        for child in value:_check_configuration(child)


def create_manifest(root,paths,configuration,environment=None):
    root=Path(root).resolve();target=root/MANIFEST_NAME
    _check_configuration(configuration)
    specs=[_spec(value) for value in paths]
    expected_environment=environment if environment is not None else collect_environment()
    if target.exists():
        old=json.loads(target.read_text(encoding='utf-8'))
        if old.get('source_specs')!=specs or old.get('configuration')!=configuration:
            raise FreezeMismatch({'manifest_digest_valid':True,'configuration_unchanged':False})
        assert_frozen(root,environment=expected_environment,configuration=configuration)
        return old
    files,bindings,missing=_inventory(specs,target)
    if missing:raise FileNotFoundError('Required frozen source paths do not exist: '+', '.join(missing))
    if not files:raise ValueError('An empty source snapshot is not a frozen benchmark.')
    value={'schema':'riskscribe.frozen_benchmark.manifest.v1','created_at_utc':datetime.now(timezone.utc).isoformat(),
        'source_specs':specs,'source_root_bindings':bindings,'files':files,'configuration':configuration,
        'environment':expected_environment,'environment_packages':list(DEFAULT_PACKAGES),
        'credential_values_collected':False}
    value['manifest_sha256']=_digest(value)
    root.mkdir(parents=True,exist_ok=True)
    # A single pre-run writer creates this file once; never replace it.
    with target.open('x',encoding='utf-8') as stream:
        json.dump(value,stream,indent=2,ensure_ascii=False,allow_nan=False)
        stream.write('\n');stream.flush();os.fsync(stream.fileno())
    return value


def verify_frozen(root,*,environment=None,configuration=None,expected_manifest_sha256=None):
    root=Path(root).resolve();target=root/MANIFEST_NAME
    try:
        value=json.loads(target.read_text(encoding='utf-8'))
        body={k:v for k,v in value.items() if k!='manifest_sha256'}
        valid=value.get('schema')=='riskscribe.frozen_benchmark.manifest.v1' and value.get('manifest_sha256')==_digest(body)
        if expected_manifest_sha256 is not None:valid=valid and value.get('manifest_sha256')==expected_manifest_sha256
        actual,bindings,missing_roots=_inventory(value['source_specs'],target)
        expected=value['files'];missing=sorted(set(expected)-set(actual));added=sorted(set(actual)-set(expected))
        common=set(expected)&set(actual)
        changed=sorted(name for name in common if expected[name]['sha256']!=actual[name]['sha256'] or expected[name]['bytes']!=actual[name]['bytes'])
        retargeted=sorted(name for name in common if expected[name]['resolved_path']!=actual[name]['resolved_path'])
        retargeted+=sorted(name for name,old in value.get('source_root_bindings',{}).items() if bindings.get(name)!=old)
        observed=environment if environment is not None else collect_environment(value.get('environment_packages',DEFAULT_PACKAGES))
        environment_ok=observed==value['environment']
        configuration_ok=configuration is None or configuration==value['configuration']
        check={'schema':'riskscribe.frozen_benchmark.check.v1','manifest_path':str(target),
            'manifest_sha256':value.get('manifest_sha256'),'manifest_digest_valid':valid,
            'checked_files':len(expected),'changed_paths':changed,'missing_paths':sorted(set(missing+missing_roots)),
            'added_paths':added,'retargeted_paths':sorted(set(retargeted)),
            'environment_unchanged':environment_ok,'configuration_unchanged':configuration_ok,
            'model_calls':0,'verification_writes':0}
        check['passed']=valid and not (changed or missing or missing_roots or added or retargeted) and environment_ok and configuration_ok
        return check
    except (OSError,ValueError,TypeError,KeyError) as exc:
        return {'schema':'riskscribe.frozen_benchmark.check.v1','passed':False,'manifest_path':str(target),
            'manifest_digest_valid':False,'error_type':type(exc).__name__,'model_calls':0,'verification_writes':0}


def assert_frozen(root,**kwargs):
    check=verify_frozen(root,**kwargs)
    if not check['passed']:raise FreezeMismatch(check)
    return check


freeze_manifest=create_manifest
