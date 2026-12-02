"""Read-only reuse of frozen paintings and content; no inference here."""
from __future__ import annotations
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import shutil

HERE=Path(__file__).resolve().parent
WORKSPACE=HERE.parents[2]
BASE=HERE.parent/'automatic_decoration'
GENERAL=HERE.parent/'generalized_template_fit'
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def now():return datetime.now(timezone.utc).isoformat()
def write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+'.writing');tmp.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8');os.replace(tmp,path)
def immutable_copy(source,target):
    source,target=Path(source),Path(target);target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists() and sha(target)!=sha(source):raise ValueError('Saved immutable artifact differs: '+str(target))
    if not target.exists():shutil.copyfile(source,target)
    return target
def snapshot_parent(source_run,output):
    source_run,output=Path(source_run).resolve(),Path(output).resolve()
    if output.is_relative_to(source_run):raise ValueError('Never write into run03.')
    target=output/'run03_preservation_snapshot.json'
    if target.exists():return read(target)
    frozen={}
    for name in ('runtime_freeze.json','orchestration_freeze.json'):
        frozen.update(read(source_run/name)['files'])
    if not all(Path(p).is_file() and sha(p)==v for p,v in frozen.items()):raise ValueError('The run03 frozen code no longer matches its audit.')
    files={p.relative_to(source_run).as_posix():sha(p) for p in sorted(source_run.rglob('*')) if p.is_file()}
    result=dict(schema='riskscribe.frozen_parent_snapshot.v1',source_run=str(source_run),captured_at=now(),files=files,frozen_code=frozen)
    write(target,result);return result
def verify_parent(snapshot):
    root=Path(snapshot['source_run']);current={p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}
    matched={name:(root/name).is_file() and sha(root/name)==value for name,value in snapshot['files'].items()}
    code={name:Path(name).is_file() and sha(name)==value for name,value in snapshot['frozen_code'].items()}
    return dict(passed=all(matched.values()) and all(code.values()) and current==set(matched),
                modified_artifacts=[k for k,v in matched.items() if not v],added_or_removed_artifacts=sorted(current.symmetric_difference(matched)),
                modified_frozen_code=[k for k,v in code.items() if not v],artifact_count=len(matched))
def cached_case(source_run,case_id):
    root=Path(source_run).resolve();manifest=read(root/'batch_manifest.json')
    matches=[r for r in manifest['cases'] if r['case_id']==case_id]
    if len(matches)!=1:raise ValueError('Unknown or duplicate case.')
    row=matches[0];folder=root/'cases'/case_id;packet=root/row['input_path']
    source=folder/'prepared/inputs/infographic.svg'
    if sha(packet)!=row['input_sha256'] or sha(source)!=row['source_svg_sha256']:raise ValueError('Frozen source content differs.')
    reuse=folder/'generation_reuse.json'
    if reuse.exists():
        prior=read(reuse);art=[dict(attempt=r['semantic_attempt'],path=r['path'],sha256=r['sha256']) for r in prior['artworks_in_original_attempt_order']]
        direction=folder/'reused_generation/art_direction'
        for p,h in prior['original_generation_files'].items():
            if sha(p)!=h:raise ValueError('Original reused-generation receipt changed.')
    else:
        ledger=read(folder/'artwork/image_calls.json')
        if any(r['status']!='completed' or r['model_requested']!='gpt-image-2' for r in ledger):raise ValueError('Uncertain cached image request.')
        art=[dict(attempt=r['semantic_attempt'],path=r['artwork_path'],sha256=r['artwork_sha256']) for r in ledger]
        direction=folder/'art_direction'
    if [r['attempt'] for r in art]!=[1,2] or any(sha(r['path'])!=r['sha256'] for r in art):raise ValueError('Need both exact cached paintings in original order.')
    return dict(case_id=case_id,input_path=str(packet),input_sha256=sha(packet),source_svg=str(source),source_svg_sha256=sha(source),
                source_case=str(folder),prepared_dir=str(folder/'prepared'),artworks=art,art_direction_path=str(direction/'art_direction.json'),
                art_direction_sha256=sha(direction/'art_direction.json'),baseline_status=read(folder/'status.json')['status'],
                original_generation_only=True,new_full_page_generations=0)
def runtime_hashes():
    own=[p for p in HERE.glob('*.py') if not p.name.startswith(('test_','tests_'))]
    deps=list(BASE.glob('*.py'))+list(GENERAL.glob('*.py'))+[GENERAL/'standard_policy.json',HERE/'policy.json',
        WORKSPACE/'tools/image_gen.py']
    return {str(p):sha(p) for p in sorted(set(own+deps)) if not p.name.startswith('test_')}

def verify_origin_runtime(prior_run,source_snapshot):
    """Verify an earlier approval against its frozen source, not edited code.

    Adaptive implementation changes are expected between runs. The supplied
    pre-change snapshot must contain the exact old adaptive runtime; unchanged
    shared validators and the image CLI are still checked at their real paths.
    No earlier run or snapshot file is written by this check.
    """
    prior_run,source_snapshot=Path(prior_run).resolve(),Path(source_snapshot).resolve()
    freeze=prior_run/'adaptive_runtime_freeze.json'
    manifest=source_snapshot/'SNAPSHOT_SHA256.json'
    if not freeze.is_file() or not manifest.is_file():raise ValueError('Approved origin requires a frozen runtime and source snapshot.')
    frozen=read(freeze).get('files',{})
    snapshots=json.loads(manifest.read_text(encoding='utf-8-sig'))
    if not isinstance(frozen,dict) or not frozen:raise ValueError('Approved origin runtime freeze is incomplete.')
    files={str(freeze):sha(freeze),str(manifest):sha(manifest)};verified={}
    for original,expected in frozen.items():
        path=Path(original).resolve()
        if path.parent==HERE:
            evidence=(source_snapshot/path.name).resolve()
            if not evidence.is_relative_to(source_snapshot) or snapshots.get(path.name)!=expected:
                raise ValueError('Approved origin snapshot does not match its frozen runtime: '+path.name)
        else:evidence=path
        if not evidence.is_file() or sha(evidence)!=expected:raise ValueError('Approved origin runtime evidence changed: '+str(evidence))
        files[str(evidence)]=expected;verified[original]=dict(evidence_path=str(evidence),sha256=expected)
    return dict(schema='riskscribe.approved_origin_runtime.v1',passed=True,source_snapshot=str(source_snapshot),
        snapshot_manifest_path=str(manifest),snapshot_manifest_sha256=sha(manifest),
        origin_runtime_freeze_path=str(freeze),origin_runtime_freeze_sha256=sha(freeze),
        runtime_files=verified,source_files=files,current_adaptive_code_not_substituted=True)
