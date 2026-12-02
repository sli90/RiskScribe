"""One whole-page image job per attempt through the unmodified official CLI.

No image SDK runner, style input, mask, local cleanup or material replacement is
used. Two semantic jobs are allowed; stock SDK transport retries are disclosed.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from PIL import Image,ImageOps

try:
    from .art_direction import _canonical,_read,_write,_safe_error,WORKSPACE
except ImportError:
    from art_direction import _canonical,_read,_write,_safe_error,WORKSPACE

MODEL='gpt-image-2'
OFFICIAL_CLI=WORKSPACE/'tools/image_gen.py'


def _sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def image_size(width,height,target_pixels=1_327_104):
    """Nearest native aspect on the legal size grid, near the stated budget."""
    if any(isinstance(v,bool) or not isinstance(v,int) or v<=0 for v in (width,height)):
        raise ValueError('Native image dimensions must be positive integers.')
    ratio=width/height
    if not 1/3<=ratio<=3:raise ValueError('The native aspect ratio is outside gpt-image-2 limits; no paid job was sent.')
    if not 655_360<=target_pixels<=8_294_400:raise ValueError('Target image pixel budget is outside model limits.')
    low=max(655_360,int(target_pixels*.8));high=min(8_294_400,int(target_pixels*1.2));choices=[]
    for w in range(16,3841,16):
        # Only legal heights near the desired ratio can improve aspect fit.
        ideal=w/ratio
        for h in {max(16,min(3840,int(ideal//16)*16)),max(16,min(3840,int(math.ceil(ideal/16))*16))}:
            if low<=w*h<=high and max(w,h)<=3*min(w,h):
                choices.append((abs(math.log((w/h)/ratio)),abs(w*h-target_pixels),w,h))
    if not choices:raise ValueError('No legal image size matches this native aspect and pixel budget.')
    _,_,w,h=min(choices)
    return f'{w}x{h}'


def generate_page(folder,blueprint_path,prompt_path,native_size,*,allow_paid=False,attempt=1,
                  cli_path=None,runner=None,timeout=600):
    """Generate immutable raw art and artwork_attempt_NN.png, never repair it.

    ``allow_paid=False`` only saves a reviewable request. A completed job can be
    reused after all hashes match. Started/failed attempts are never repeated.
    ``runner`` is a subprocess-compatible test seam, not an image implementation.
    """
    if isinstance(attempt,bool) or attempt not in (1,2):raise ValueError('The whole-page experiment permits at most two image attempts.')
    folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    blueprint=Path(blueprint_path).resolve();prompt=Path(prompt_path).resolve()
    cli=Path(cli_path or OFFICIAL_CLI).resolve()
    if not cli.is_file():raise ValueError('The official imagegen CLI is unavailable; no substitute backend is allowed.')
    if runner is None and cli!=OFFICIAL_CLI.resolve():raise ValueError('Live image calls must use the installed unmodified official imagegen CLI.')
    if not blueprint.is_file() or not prompt.is_file() or not prompt.read_text(encoding='utf-8').strip():
        raise ValueError('Exactly one measured blueprint and a nonempty prompt file are required.')
    if blueprint.stat().st_size>=50*1024*1024:raise ValueError('Blueprint exceeds the native image input size limit.')
    if not isinstance(native_size,(tuple,list)) or len(native_size)!=2:raise ValueError('A native width and height are required.')
    size=image_size(*native_size);requested=tuple(map(int,size.split('x')))
    with Image.open(blueprint) as image:
        if image.size!=tuple(native_size):raise ValueError('Blueprint must retain the exact native content canvas.')
        if image.convert('RGBA').getchannel('A').getextrema()!=(255,255):raise ValueError('Blueprint must be opaque.')
    raw=folder/f'model_artwork_attempt_{attempt:02d}.png';art=folder/f'artwork_attempt_{attempt:02d}.png'
    log=folder/f'image_attempt_{attempt:02d}.log';request_path=folder/f'image_request_attempt_{attempt:02d}.json'
    command=[sys.executable,str(cli),'edit','--model',MODEL,'--image',str(blueprint),
             '--prompt-file',str(prompt),'--size',size,'--quality','high','--background','opaque',
             '--output-format','png','--n','1','--no-augment','--out',str(raw)]
    request=dict(model_requested=MODEL,command=command,official_cli_path=str(cli),official_cli_sha256=_sha(cli),
        blueprint_path=str(blueprint),blueprint_sha256=_sha(blueprint),prompt_path=str(prompt),prompt_sha256=_sha(prompt),
        requested_size=list(requested),native_canvas=list(native_size),semantic_attempt=attempt,
        image_input_count=1,style_reference_supplied=False,mask_supplied=False,
        no_local_cleanup_or_whitewash=True,application_invocations_per_attempt=1,maximum_semantic_image_jobs=2,
        wrapper_retry_count=0,official_cli_sdk_default_max_retries=2,
        transport_HTTP_request_count_not_claimed=True)
    fingerprint=hashlib.sha256(_canonical(request)).hexdigest()
    ledger_path=folder/'image_calls.json';ledger=_read(ledger_path) if ledger_path.exists() else []
    if not isinstance(ledger,list):raise ValueError('Image call ledger must be preserved as a list.')
    existing=[row for row in ledger if row.get('semantic_attempt')==attempt]
    if existing:
        row=existing[0]
        if row.get('request_fingerprint')!=fingerprint:raise ValueError('Image attempt inputs changed; prior paid outputs are preserved.')
        if row.get('status')!='completed':raise ValueError('This image job was already attempted; automatic duplicate invocation is disabled.')
        if not raw.is_file() or not art.is_file() or _sha(raw)!=row['raw_artwork_sha256'] or _sha(art)!=row['artwork_sha256']:
            raise ValueError('Completed image outputs changed or are incomplete.')
        return row
    if len(ledger)>=2 or any('semantic_attempt' not in row for row in ledger):raise ValueError('No further image job fits this experiment ledger.')
    if attempt!=len(ledger)+1:raise ValueError('Image attempts must be consecutive and individually auditable.')
    if raw.exists() or art.exists():raise ValueError('Existing image outputs are preserved; use a fresh attempt.')
    if request_path.exists() and _read(request_path)!=request:raise ValueError('Prepared image request changed; use a fresh experiment.')
    _write(request_path,request)
    if not allow_paid:return dict(status='request_prepared_no_paid_call',request_fingerprint=fingerprint,**request)
    if runner is None:
        from dotenv import load_dotenv
        load_dotenv(WORKSPACE/'.env',override=False)
        if not os.getenv('OPENAI_API_KEY'):raise RuntimeError('OPENAI_API_KEY is unavailable; no image job was sent.')
    runner=runner or subprocess.run
    row=dict(status='started',request_fingerprint=fingerprint,**request);ledger.append(row);_write(ledger_path,ledger)
    started=time.monotonic()
    try:
        with log.open('w',encoding='utf-8') as stream:
            result=runner(command,stdout=stream,stderr=subprocess.STDOUT,timeout=timeout)
        row['returncode']=result.returncode
        if result.returncode!=0 or not raw.is_file():raise RuntimeError('Official image CLI failed; the saved log and attempted job are retained.')
        if _sha(cli)!=request['official_cli_sha256'] or _sha(blueprint)!=request['blueprint_sha256'] or _sha(prompt)!=request['prompt_sha256']:
            raise ValueError('An image input or the official CLI changed during the job.')
        with Image.open(raw) as image:
            if image.size!=requested:raise ValueError('Raw image dimensions differ from the explicit model request; raw output is retained.')
            if image.convert('RGBA').getchannel('A').getextrema()!=(255,255):raise ValueError('Raw model artwork is not opaque; no local alpha repair is allowed.')
            rgb=image.convert('RGB')
            ImageOps.fit(rgb,tuple(native_size),method=Image.Resampling.LANCZOS,centering=(.5,.5)).save(art)
        native_ratio=native_size[0]/native_size[1];raw_ratio=requested[0]/requested[1]
        row.update(status='completed',raw_artwork_path=str(raw),artwork_path=str(art),
            raw_artwork_sha256=_sha(raw),artwork_sha256=_sha(art),output_mode='RGB',
            sizing='Uniform LANCZOS center-cover from the nearest legal aspect; no letterboxing, painted fill or unequal-axis scaling.',
            relative_aspect_error=abs(raw_ratio/native_ratio-1),
            retained_model_image_area_fraction=min(raw_ratio/native_ratio,native_ratio/raw_ratio),
            output_model_metadata_available=False,
            model_verification='Explicit gpt-image-2 command and immutable official CLI payload; CLI does not expose returned model metadata.',
            style_reference_supplied=False,local_repair_used=False,whitewash_used=False)
    except Exception as error:
        row.update(status='failed',exception_class=type(error).__name__,safe_error_message=_safe_error(error))
        raise
    finally:
        if log.exists():
            text=log.read_text(encoding='utf-8',errors='replace')
            for secret in (os.getenv('OPENAI_API_KEY'),os.getenv('OPENAI_ADMIN_KEY')):
                if secret:text=text.replace(secret,'[REDACTED]')
            text=re.sub(r'sk-[A-Za-z0-9_-]{8,}','[REDACTED]',text)
            log.write_text(text,encoding='utf-8');row['cli_log_sha256']=_sha(log)
        row['elapsed_seconds']=round(time.monotonic()-started,2);_write(ledger_path,ledger)
    return row
