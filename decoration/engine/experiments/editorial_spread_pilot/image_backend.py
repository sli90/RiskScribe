"""Exactly one full-spread GPT Image 2 job per case via the stock image CLI."""
from __future__ import annotations
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from PIL import Image,ImageOps
from common import HERE,WORKSPACE,CASES,read,write,sha,digest

OFFICIAL_CLI=WORKSPACE/'tools/image_gen.py'
MODEL='gpt-image-2'

def safe_error(value):
    result=str(value)
    for name in ('OPENAI_API_KEY','OPENAI_ADMIN_KEY','HF_TOKEN'):
        if os.getenv(name):result=result.replace(os.getenv(name),'[REDACTED]')
    return re.sub(r'(?:sk[-_]|hf_)[A-Za-z0-9_-]{8,}','[REDACTED]',result)[:6000]

def _environment(folder,receipt_name):
    env=dict(os.environ)
    bootstrap=str((HERE/'budget_bootstrap').resolve())
    env['PYTHONPATH']=bootstrap+(os.pathsep+env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    env['RISKSCRIBE_IMAGE_BUDGET_RECEIPT']=str((folder/receipt_name).resolve())
    env['OPENAI_LOG']='info'
    return env

def verify_transport_budget(folder,*,runner=None):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    env=_environment(folder,'budget_preflight.json')
    command=[sys.executable,'-c',"import openai; c=openai.OpenAI(api_key='offline-budget-probe'); assert c.max_retries==0; c.close(); print('Transport retries: 0; preflight API calls: 0')"]
    result=(runner or subprocess.run)(command,env=env,capture_output=True,text=True,timeout=60)
    if result.returncode:raise RuntimeError('Strict image-call budget preflight failed: '+safe_error(result.stderr))
    receipt=read(folder/'budget_preflight.json')
    if receipt.get('max_retries')!=0 or receipt.get('image_api_called_by_bootstrap') is not False:
        raise ValueError('The stock CLI transport budget is not zero-retry.')
    return receipt

def generate_spread(case_id,folder,blueprint,prompt,native_size,*,allow_paid=False,runner=None,timeout=900):
    if case_id not in CASES:raise ValueError('Only the three requested cases may generate artwork.')
    folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    lock=folder/'.image_job.lock'
    try:descriptor=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
    except FileExistsError as error:raise ValueError('Another invocation owns this single image job; no duplicate call was made.') from error
    try:
        with os.fdopen(descriptor,'w',encoding='utf-8') as stream:stream.write(f'pid={os.getpid()}')
        return _generate_spread_locked(case_id,folder,blueprint,prompt,native_size,allow_paid=allow_paid,runner=runner,timeout=timeout)
    finally:lock.unlink(missing_ok=True)

def _generate_spread_locked(case_id,folder,blueprint,prompt,native_size,*,allow_paid=False,runner=None,timeout=900):
    if case_id not in CASES:raise ValueError('Only the three requested cases may generate artwork.')
    folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    blueprint,prompt=Path(blueprint).resolve(),Path(prompt).resolve()
    width,height=map(int,native_size)
    if width%16 or height%16 or max(width,height)>3840 or max(width,height)>3*min(width,height) or not 655360<=width*height<=8294400:
        raise ValueError('Expanded native canvas is outside GPT Image 2 limits; no request sent.')
    if not OFFICIAL_CLI.is_file():raise ValueError('The installed unmodified imagegen CLI is required.')
    with Image.open(blueprint) as image:
        if image.size!=(width,height) or image.convert('RGBA').getchannel('A').getextrema()!=(255,255):
            raise ValueError('The expanded guide must be opaque and match the exact requested canvas.')
    if not prompt.is_file() or not prompt.read_text(encoding='utf-8').strip():raise ValueError('A complete art-direction prompt is required.')
    raw=folder/'raw_full_spread.png';art=folder/'artwork.png';log=folder/'image_call.log'
    command=[sys.executable,str(OFFICIAL_CLI),'edit','--model',MODEL,'--image',str(blueprint),
        '--prompt-file',str(prompt),'--size',f'{width}x{height}','--quality','high',
        '--background','opaque','--output-format','png','--n','1','--no-augment','--out',str(raw)]
    request=dict(schema='riskscribe.editorial_spread_image_request.v1',case_id=case_id,model_requested=MODEL,
        command=command,official_cli_path=str(OFFICIAL_CLI),official_cli_sha256=sha(OFFICIAL_CLI),
        blueprint_path=str(blueprint),blueprint_sha256=sha(blueprint),prompt_path=str(prompt),prompt_sha256=sha(prompt),
        native_canvas=[width,height],requested_size=[width,height],semantic_attempt=1,
        full_spread_generation=True,blueprint_is_structural_reference=True,image_input_count=1,
        mask_supplied=False,masked_edit=False,style_reference_supplied=False,
        maximum_image_jobs_per_case=1,maximum_pilot_image_jobs=3,wrapper_retry_count=0,
        sdk_transport_max_retries=0,budget_bootstrap_path=str(HERE/'budget_bootstrap/sitecustomize.py'),
        budget_bootstrap_sha256=sha(HERE/'budget_bootstrap/sitecustomize.py'),vlm_reviews=0,theme_llm_calls=0)
    fingerprint=digest(request);ledger_path=folder/'image_calls.json';request_path=folder/'image_request.json'
    if ledger_path.exists():
        ledger=read(ledger_path)
        if len(ledger)!=1 or ledger[0].get('request_fingerprint')!=fingerprint:raise ValueError('One-job generation provenance differs.')
        row=ledger[0]
        if row.get('status')!='completed':raise ValueError('This job was already attempted; no automatic duplicate is permitted.')
        if sha(raw)!=row['raw_artwork_sha256'] or sha(art)!=row['artwork_sha256']:raise ValueError('A completed image output changed.')
        return row
    if raw.exists() or art.exists():raise ValueError('An unaccounted image output already exists; preserve it instead of generating twice.')
    if request_path.exists() and read(request_path)!=request:raise ValueError('Prepared image request changed; preserve its inputs.')
    write(request_path,request)
    if not allow_paid:return dict(status='prepared_no_api_call',request_fingerprint=fingerprint,**request)
    if runner is None:
        from dotenv import load_dotenv
        load_dotenv(WORKSPACE/'.env',override=False)
        if not os.getenv('OPENAI_API_KEY'):raise RuntimeError('An API key is unavailable; no image job was sent.')
        verify_transport_budget(folder)
    row=dict(status='started',request_fingerprint=fingerprint,**request)
    write(ledger_path,[row]);started=time.monotonic()
    try:
        with log.open('w',encoding='utf-8') as stream:
            result=(runner or subprocess.run)(command,stdout=stream,stderr=subprocess.STDOUT,
                env=_environment(folder,'sdk_budget.json'),timeout=timeout)
        row['returncode']=result.returncode
        if result.returncode or not raw.is_file():raise RuntimeError('The one permitted image job failed; its request/log remain preserved.')
        budget=read(folder/'sdk_budget.json')
        if budget.get('max_retries')!=0:raise ValueError('The dispatched CLI did not preserve the strict transport budget.')
        if sha(OFFICIAL_CLI)!=request['official_cli_sha256'] or sha(blueprint)!=request['blueprint_sha256'] or sha(prompt)!=request['prompt_sha256']:
            raise ValueError('The official CLI or image input changed during generation.')
        with Image.open(raw) as picture:
            row['returned_size']=list(picture.size)
            image=picture.convert('RGB')
            if image.size!=(width,height):image=ImageOps.fit(image,(width,height),method=Image.Resampling.LANCZOS)
            image.save(art)
        row.update(status='completed',raw_artwork_path=str(raw),raw_artwork_sha256=sha(raw),artwork_path=str(art),
            artwork_sha256=sha(art),sdk_budget_receipt_path=str(folder/'sdk_budget.json'),sdk_budget_receipt_sha256=sha(folder/'sdk_budget.json'),
            application_image_calls=1,transport_retry_count=0,
            endpoint='images.edit with a structural blueprint reference, no existing artwork and no mask',
            output_model_metadata_available=False)
    except BaseException as error:
        row.update(status='failed',exception_class=type(error).__name__,error=safe_error(error));raise
    finally:
        if log.exists():
            text=log.read_text(encoding='utf-8',errors='replace')
            for key in ('OPENAI_API_KEY','OPENAI_ADMIN_KEY','HF_TOKEN'):
                if os.getenv(key):text=text.replace(os.getenv(key),'[REDACTED]')
            text=re.sub(r'(?:sk[-_]|hf_)[A-Za-z0-9_-]{8,}','[REDACTED]',text)
            log.write_text(text,encoding='utf-8')
            row['cli_log_sha256']=sha(log)
            row['logged_image_http_requests']=len(re.findall(r'HTTP Request: POST .*?/v1/images/(?:edits|generations)',text))
        row['elapsed_seconds']=round(time.monotonic()-started,2);write(ledger_path,[row])
    return row
