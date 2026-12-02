"""One masked seam job through the unchanged stock CLI, with zero retries.

Only an artwork candidate is returned. The frozen seam compositor still owns
pixel-exact protection of every noneditable native region at full resolution.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from PIL import Image,ImageOps

HERE=Path(__file__).resolve().parent


def _load_dependencies():
    # Historical fitters use the public image_backend/common names too. Bind
    # this wrapper to its own sibling implementation, without changing theirs.
    def load(name,path):
        spec=importlib.util.spec_from_file_location(name,path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
    common=load('_unified_masked_common',HERE/'common.py')
    prior=sys.modules.get('common')
    try:
        sys.modules['common']=common
        return load('_unified_masked_budget_backend',HERE/'image_backend.py')
    finally:
        if prior is None:sys.modules.pop('common',None)
        else:sys.modules['common']=prior


backend=_load_dependencies()
MODEL='gpt-image-2'


def _read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def _sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def _digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def _write(path,value):
    path=Path(path);temp=path.with_name(path.name+'.writing')
    temp.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8');os.replace(temp,path)


def legal_image_size(width,height):
    """Nearest legal image request; full-resolution seam ownership stays native."""
    if any(isinstance(n,bool) or not isinstance(n,int) or n<=0 for n in (width,height)):
        raise ValueError('Positive integral native canvas dimensions are required.')
    def legal(w,h):return w%16==h%16==0 and max(w,h)<=3840 and max(w,h)<=3*min(w,h) and 655360<=w*h<=8294400
    if legal(width,height):return width,height
    ratio=max(1/3,min(3,width/height));area=max(655360,min(8294400,width*height))
    ideal_w=math.sqrt(area*ratio);ideal_h=math.sqrt(area/ratio)
    factor=min(1,3840/max(ideal_w,ideal_h));ideal_w*=factor;ideal_h*=factor
    candidates=[]
    center_w=max(16,min(3840,round(ideal_w/16)*16));center_h=max(16,min(3840,round(ideal_h/16)*16))
    for dw in range(-64,81,16):
        for dh in range(-64,81,16):
            w,h=center_w+dw,center_h+dh
            if w>0 and h>0 and legal(w,h):
                score=abs(math.log((w/h)/ratio))*4+abs(math.log((w*h)/area))
                candidates.append((score,w,h))
    if not candidates:raise ValueError('No legal GPT Image 2 request size can represent this native canvas.')
    _,w,h=min(candidates);return w,h


def _validate(preparation,native_size):
    if preparation.get('status')!='prepared':raise ValueError('A completed deterministic seam preparation is required.')
    if preparation.get('contains_native_content') is not False:raise ValueError('Masked image inputs must be artwork-only.')
    width,height=native_size;requested=legal_image_size(width,height)
    seeded=Path(preparation['seeded_artwork_path']).resolve();mask=Path(preparation['api_mask_path']).resolve()
    for path,key in ((seeded,'seeded_artwork_path'),(mask,'api_mask_path')):
        if not path.is_file() or path.suffix.lower()!='.png' or path.stat().st_size>=50*1024*1024:
            raise ValueError('Seeded artwork and RGBA mask must be PNGs smaller than 50 MiB.')
        if _sha(path)!=preparation.get('artifact_sha256',{}).get(key):raise ValueError('A deterministic preparation artifact changed.')
    with Image.open(seeded) as picture:
        if picture.size!=(width,height) or picture.convert('RGBA').getchannel('A').getextrema()!=(255,255):
            raise ValueError('The seeded artwork must be opaque and retain the exact native canvas.')
    with Image.open(mask) as picture:
        if picture.size!=(width,height) or 'A' not in picture.getbands():raise ValueError('The mask must carry native-size alpha.')
        histogram=picture.getchannel('A').histogram()
    if not histogram[0] or not histogram[255]:raise ValueError('A seam mask needs fully editable and fully protected pixels; full-page edits are forbidden.')
    stats=dict(mask_semantics='alpha0=editable seam; alpha255=protected; intermediate=feather',
        fully_editable_pixels=histogram[0],protected_pixels=histogram[255],
        feather_pixels=sum(histogram[1:255]),editable_support_fraction=1-histogram[255]/(width*height))
    return seeded,mask,requested,stats


def generate_masked_seam(*,cache,preparation,prompt,outdir,native_size,allow_paid=False,runner=None,timeout=900):
    """Route-A callback contract; one durable dispatch and no automatic retry."""
    outdir=Path(outdir).resolve();outdir.mkdir(parents=True,exist_ok=True)
    lock=outdir/'.masked_image_job.lock'
    try:descriptor=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
    except FileExistsError as error:raise ValueError('Another invocation owns this single masked job; no duplicate was dispatched.') from error
    try:
        with os.fdopen(descriptor,'w',encoding='utf-8') as stream:stream.write(f'pid={os.getpid()}')
        return _locked(cache,preparation,prompt,outdir,native_size,allow_paid=allow_paid,runner=runner,timeout=timeout)
    finally:lock.unlink(missing_ok=True)


def masked_edit_callback(*,cache,preparation,prompt,outdir,native_size,runner=None,timeout=900):
    """Authorized pipeline callback; paid policy is set by the parent runner."""
    return generate_masked_seam(cache=cache,preparation=preparation,prompt=prompt,outdir=outdir,
        native_size=native_size,allow_paid=True,runner=runner,timeout=timeout)


def _locked(cache,preparation,prompt,outdir,native_size,*,allow_paid=False,runner=None,timeout=900):
    if not isinstance(native_size,(tuple,list)) or len(native_size)!=2:raise ValueError('A native width and height are required.')
    if isinstance(timeout,bool) or not isinstance(timeout,(int,float)) or not math.isfinite(timeout) or timeout<=0:raise ValueError('A finite positive CLI timeout is required.')
    seeded,mask,requested,stats=_validate(preparation,tuple(native_size))
    if not backend.OFFICIAL_CLI.is_file():raise ValueError('The installed unmodified stock imagegen CLI is required.')
    text=prompt.read_text(encoding='utf-8') if isinstance(prompt,Path) else str(prompt)
    if not text.strip():raise ValueError('A nonempty seam-only edit prompt is required.')
    prompt_path=outdir/'seam_prompt.txt'
    if prompt_path.exists() and prompt_path.read_text(encoding='utf-8')!=text:raise ValueError('The prepared prompt changed; preserve the existing job.')
    if not prompt_path.exists():prompt_path.write_text(text,encoding='utf-8')
    raw=outdir/'raw_masked_edit.png';art=outdir/'native_seam_candidate.png';log=outdir/'masked_image_call.log'
    command=[sys.executable,str(backend.OFFICIAL_CLI),'edit','--model',MODEL,'--image',str(seeded),'--mask',str(mask),
        '--prompt-file',str(prompt_path),'--size',f'{requested[0]}x{requested[1]}','--quality','high',
        '--background','opaque','--output-format','png','--n','1','--no-augment','--out',str(raw)]
    request=dict(schema='riskscribe.unified.masked_image_request.v1',case_id=cache.get('case_id'),model_requested=MODEL,
        command=command,official_cli_path=str(backend.OFFICIAL_CLI),official_cli_sha256=_sha(backend.OFFICIAL_CLI),
        seeded_artwork_path=str(seeded),seeded_artwork_sha256=_sha(seeded),api_mask_path=str(mask),api_mask_sha256=_sha(mask),
        prompt_path=str(prompt_path),prompt_sha256=_sha(prompt_path),native_canvas=list(native_size),requested_size=list(requested),
        preparation_sha256=_digest(preparation),source_svg_sha256=cache.get('source_svg_sha256'),
        semantic_attempt=1,masked_edit=True,mask_supplied=True,image_input_count=1,full_page_regeneration=False,
        maximum_masked_image_jobs=1,wrapper_retry_count=0,sdk_transport_max_retries=0,
        downstream_hard_mask_composite_required=True,model_mask_boundaries_are_prompt_guided=True,
        candidate_reprojected_to_native_before_exact_seam_composite=True,
        budget_bootstrap_sha256=_sha(HERE/'budget_bootstrap/sitecustomize.py'),**stats)
    fingerprint=_digest(request);ledger_path=outdir/'masked_image_calls.json';request_path=outdir/'masked_image_request.json'
    if request_path.exists() and _read(request_path)!=request:raise ValueError('The masked request inputs changed; the previous job is preserved.')
    if ledger_path.exists():
        ledger=_read(ledger_path)
        if not isinstance(ledger,list) or len(ledger)!=1 or ledger[0].get('request_fingerprint')!=fingerprint:
            raise ValueError('Masked job provenance exceeds the one-job budget or differs.')
        row=ledger[0]
        if row.get('status')!='completed':raise ValueError('This masked job was already attempted; no automatic retry is permitted.')
        if not raw.is_file() or not art.is_file() or _sha(raw)!=row.get('raw_artwork_sha256') or _sha(art)!=row.get('artwork_sha256'):
            raise ValueError('A completed masked output changed.')
        return dict(row,reused_completed_job=True,new_application_image_calls=0)
    if raw.exists() or art.exists():raise ValueError('An unaccounted candidate already exists; no duplicate generation is allowed.')
    _write(request_path,request)
    if not allow_paid:return dict(status='prepared_no_api_call',request_fingerprint=fingerprint,api_calls=0,**request)
    if runner is None:
        from dotenv import load_dotenv
        load_dotenv(backend.WORKSPACE/'.env',override=False)
        if not os.getenv('OPENAI_API_KEY'):raise RuntimeError('An API key is unavailable; no masked job was sent.')
        backend.verify_transport_budget(outdir)
    row=dict(status='started',request_fingerprint=fingerprint,**request)
    _write(ledger_path,[row]);started=time.monotonic()
    try:
        with log.open('w',encoding='utf-8') as stream:
            result=(runner or subprocess.run)(command,stdout=stream,stderr=subprocess.STDOUT,
                env=backend._environment(outdir,'sdk_budget.json'),timeout=timeout)
        row['returncode']=result.returncode
        if result.returncode or not raw.is_file():raise RuntimeError('The one permitted masked image job failed; no retry will be made.')
        budget=_read(outdir/'sdk_budget.json')
        if budget.get('max_retries')!=0 or budget.get('image_api_called_by_bootstrap') is not False:
            raise ValueError('The masked CLI failed the zero-retry transport audit.')
        if _sha(seeded)!=request['seeded_artwork_sha256'] or _sha(mask)!=request['api_mask_sha256'] or _sha(backend.OFFICIAL_CLI)!=request['official_cli_sha256']:
            raise ValueError('An input or the stock CLI changed during dispatch.')
        with Image.open(raw) as picture:
            row['returned_size']=list(picture.size);candidate=picture.convert('RGB')
            if candidate.size!=tuple(native_size):candidate=ImageOps.fit(candidate,tuple(native_size),method=Image.Resampling.LANCZOS)
            candidate.save(art)
        row.update(status='completed',raw_artwork_path=str(raw),raw_artwork_sha256=_sha(raw),artwork_path=str(art),artwork_sha256=_sha(art),
            sdk_budget_receipt_path=str(outdir/'sdk_budget.json'),sdk_budget_receipt_sha256=_sha(outdir/'sdk_budget.json'),
            application_image_calls=1,new_application_image_calls=1,transport_retry_count=0,
            endpoint='images.edit with preseeded cached painting and alpha seam mask',output_model_metadata_available=False)
    except BaseException as error:
        row.update(status='failed_or_uncertain',error=backend.safe_error(error),exception_class=type(error).__name__);raise
    finally:
        if log.exists():
            text=log.read_text(encoding='utf-8',errors='replace')
            for key in ('OPENAI_API_KEY','OPENAI_ADMIN_KEY','HF_TOKEN'):
                if os.getenv(key):text=text.replace(os.getenv(key),'[REDACTED]')
            text=re.sub(r'(?:sk[-_]|hf_)[A-Za-z0-9_-]{8,}','[REDACTED]',text)
            log.write_text(text,encoding='utf-8');row['cli_log_sha256']=_sha(log)
        row['elapsed_seconds']=round(time.monotonic()-started,3);_write(ledger_path,[row])
    return row
