"""Finish saved Claude SVG compiler repairs while the live batch continues.

This recovery helper never renders, changes a job, or creates a fresh design.
It fills only the same durable code-repair stage used by generate_art. A
subsequent ordinary controller invocation performs all fitting and approval.
"""
from __future__ import annotations
import sys
sys.dont_write_bytecode=True
from pathlib import Path
from datetime import datetime,timezone
import argparse,json,time,subprocess
import providers as p

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True)
    parser.add_argument('--allow-api-calls',action='store_true');parser.add_argument('--resume-after',action='store_true')
    args=parser.parse_args()
    if not args.allow_api_calls:raise ValueError('This authorized recovery requires --allow-api-calls.')
    root=Path(args.output).resolve();rows=[];seen=set()
    def scan():
        for file in sorted((root/'jobs'/'claude').glob('case_*/job.json')):
            job=p.read(file);folder=file.parent/'art';ledger=folder/'ledger.json'
            if job.get('status')!='stage_failed' or job.get('failed_stage')!='background_generation' or not ledger.is_file():continue
            original=p.read(ledger)
            if original.get('status')!='completed':continue
            identity=(str(file),original.get('response_sha256'))
            if identity in seen or (folder/'code_repair'/'ledger.json').exists():continue
            if (root/'provider_blocks'/'claude.json').exists():continue
            source=folder/'response_text.txt'
            if not source.is_file() or p.sha(source)!=original['response_sha256']:continue
            code=source.read_text(encoding='utf-8');info=p.read(root/'inputs'/job['case_id']/'case_info.json')
            size=p.provider_canvas(info)['request_canvas']
            try:p.validate_svg(code,size)
            except Exception:pass
            else:seen.add(identity);continue
            seen.add(identity);row={'case_id':job['case_id'],'stage':'svg_code_repair','created_at':datetime.now(timezone.utc).isoformat()}
            try:
                p._validate_claude_art(p.PROFILES['claude'],code,size,folder)
                row['status']='validated_code_saved'
            except Exception as exc:
                row.update(status='failed_or_uncertain',error=p.safe_error(exc))
                if getattr(exc,'status_code',None) in {401,402}:
                    p.write(root/'provider_blocks'/'claude.json',{'reason':'Provider authentication/credit failure in SVG code repair','error':p.safe_error(exc)})
            rows.append(row);p.write(root/'compiler_worker_status.json',{'records':rows,'job_files_modified':False,'renders':0})
            print(json.dumps(row),flush=True)
    while (root/'.run.lock').exists():
        scan();time.sleep(10)
    scan()
    if args.resume_after:
        command=[sys.executable,str(Path(__file__).with_name('run.py')),'--output',str(root),
            '--allow-api-calls','--workers','4','--retry-cpu-failures','--recheck-cpu-revision','--resume-generated-svg']
        print(json.dumps({'event':'starting_normal_controller_resume','compiler_calls_finished':True}),flush=True)
        raise SystemExit(subprocess.run(command).returncode)

if __name__=='__main__':main()
