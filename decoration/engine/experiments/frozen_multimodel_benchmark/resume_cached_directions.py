"""Resume locally valid saved directions after the active batch drains."""
import sys
sys.dont_write_bytecode=True
import argparse,json,subprocess,time
from pathlib import Path
import providers as p
import prompts

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);parser.add_argument('--allow-api-calls',action='store_true')
    args=parser.parse_args()
    if not args.allow_api_calls:raise ValueError('The authorized pipeline continuation requires --allow-api-calls.')
    root=Path(args.output).resolve()
    while (root/'.run.lock').exists():time.sleep(10)
    cases=set();profiles=set();selected=[]
    for path in (root/'jobs').glob('*/*/job.json'):
        job=p.read(path);ledger=path.parent/'direction'/'ledger.json';raw=path.parent/'direction'/'response_text.txt'
        if job.get('status')!='stage_failed' or job.get('failed_stage')!='art_direction' or not ledger.is_file():continue
        record=p.read(ledger)
        if record.get('status')!='completed' or not raw.is_file() or p.sha(raw)!=record.get('response_sha256'):continue
        info=p.read(root/'inputs'/job['case_id']/'case_info.json')
        manifest=p.read(Path(info['original_cache']['prepared_dir'])/'canonical_manifest.json')
        try:prompts.validate_direction(p.json_text(raw.read_text(encoding='utf-8')),manifest)
        except Exception:continue
        cases.add(job['case_id']);profiles.add(job['profile_id']);selected.append({'case_id':job['case_id'],'profile':job['profile_id'],'cached_response_sha256':record['response_sha256']})
    p.write(root/'cached_direction_continuation.json',{'selected':selected,'direction_calls_repeated':0,'native_content_modified':False})
    if not cases:print(json.dumps({'event':'cached_direction_continuation_not_needed'}),flush=True);return
    print(json.dumps({'event':'resuming_cached_directions','selected':selected,'repeated_direction_calls':0}),flush=True)
    command=[sys.executable,str(Path(__file__).with_name('run.py')),'--output',str(root),'--allow-api-calls','--workers','4',
        '--retry-cpu-failures','--cases',*sorted(cases),'--profiles',*sorted(profiles)]
    raise SystemExit(subprocess.run(command).returncode)

if __name__=='__main__':main()
