"""Bookkeeping and frozen inputs for the unified twenty-case controller."""
from __future__ import annotations
import hashlib
import importlib.util
import json
import os
from pathlib import Path
from datetime import datetime,timezone

HERE=Path(__file__).resolve().parent
PIPELINE=HERE.parents[1]
WORKSPACE=PIPELINE.parent
CASES=tuple(f'case_{number:02d}' for number in range(1,21))

def now():return datetime.now(timezone.utc).isoformat()
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.writing')
    temporary.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')
    os.replace(temporary,path)
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def source_cache(source_run,case_id):
    if case_id not in CASES:raise ValueError('Unknown case in the canonical twenty-case cohort.')
    spec=importlib.util.spec_from_file_location('spread_frozen_provenance',HERE.parent/'adaptive_decoration_v2/provenance.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.cached_case(source_run,case_id)

def preserve_inputs(output,runs):
    target=Path(output)/'prior_preservation_snapshot.json'
    if target.exists():return read(target)
    entries=[]
    for value in runs:
        root=Path(value).resolve()
        if Path(output).resolve().is_relative_to(root):raise ValueError('Never write the pilot into an earlier run.')
        frozen={}
        for name in ('runtime_freeze.json','orchestration_freeze.json','adaptive_runtime_freeze.json'):
            if (root/name).is_file():frozen.update(read(root/name).get('files',{}))
        for name in ('experiment.json','pilot_request.json'):
            if (root/name).is_file():frozen.update(read(root/name).get('runtime',{}))
        if not all(Path(p).is_file() and sha(p)==v for p,v in frozen.items()):raise ValueError('A prior frozen dependency already differs.')
        files={path.relative_to(root).as_posix():sha(path) for path in sorted(root.rglob('*')) if path.is_file()}
        entries.append(dict(path=str(root),files=files,frozen_dependencies=frozen))
    result=dict(schema='riskscribe.editorial_spread_preservation.v1',captured_at=now(),runs=entries)
    write(target,result);return result

def verify_preservation(snapshot):
    results=[]
    for entry in snapshot['runs']:
        root=Path(entry['path']);current={p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}
        changed=[p for p,h in entry['files'].items() if not(root/p).is_file() or sha(root/p)!=h]
        extra=sorted(current.symmetric_difference(entry['files']))
        code=[p for p,h in entry['frozen_dependencies'].items() if not Path(p).is_file() or sha(p)!=h]
        results.append(dict(path=str(root),artifact_count=len(entry['files']),modified_artifacts=changed,
                            added_or_removed_artifacts=extra,modified_frozen_dependencies=code,passed=not(changed or extra or code)))
    return dict(passed=all(row['passed'] for row in results),runs=results)
