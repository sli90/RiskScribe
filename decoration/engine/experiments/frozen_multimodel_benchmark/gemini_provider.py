"""Gemini-only text, artwork and prompt-guided seam-edit adapters.

Importing this module never creates a client or sends a model request. The
controller supplies its shared CPU geometry and normalization helpers through
``configure_shared``. No OpenAI/Claude inference function is used here.

Gemini generateContent accepts conversational image-edit instructions, rather
than an enforced native inpainting mask. Rescue therefore sends a visible
binary mask guide and records that limitation; the CPU compositor must apply
the original exact seam mask afterward.
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode=True
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
import hashlib
import os
import re
import time

from dotenv import dotenv_values
from PIL import Image

SHARED=None
TIMING=None
DEFAULT_PROFILE={
    'id':'gemini','label':'Gemini','art_model':'gemini-3-pro-image',
    'reasoning_model':'gemini-3.1-pro-preview','method':'raster_image_generation',
    'image_size':'2K',
}


def configure_shared(shared,timing_module=None):
    """Bind only local I/O, geometry, preview and normalization helpers."""
    global SHARED,TIMING
    required=('read','write','sha','digest','_preview','provider_canvas','layout_geometry','normalize_art')
    if any(not callable(getattr(shared,name,None)) for name in required):
        raise ValueError('Gemini adapter requires the shared CPU/provider helper contract.')
    SHARED=shared;TIMING=timing_module


def _shared():
    if SHARED is None:raise RuntimeError('Call configure_shared(shared) before using Gemini stages.')
    return SHARED


def _profile(profile):
    if profile.get('id')!='gemini':raise ValueError('Gemini adapter cannot dispatch another provider profile.')
    for key in ('reasoning_model','art_model'):
        if not str(profile.get(key,'')).startswith('gemini-'):
            raise ValueError('Explicit Gemini model ID required: '+key)
    if profile.get('image_size','2K')!='2K':
        raise ValueError('The frozen Gemini image tier is 2K; use a new configuration for another tier.')


def credential(profile=None,env_file=None):
    if profile is not None:_profile(profile)
    p=_shared();path=Path(env_file) if env_file else Path(p.WORKSPACE)/'.env'
    values=dotenv_values(path)
    for name in ('GEMINI_IMAGE','GEMINI_API_KEY','GOOGLE_API_KEY'):
        candidates=[values.get(name),os.getenv(name)] if name=='GEMINI_IMAGE' else [os.getenv(name),values.get(name)]
        for value in candidates:
            if value and str(value).strip():return str(value).strip(),name
    raise ValueError('Missing configured Gemini credential: GEMINI_IMAGE, GEMINI_API_KEY or GOOGLE_API_KEY.')


def safe_error(error):
    text=str(error);p=_shared()
    values=dotenv_values(Path(p.WORKSPACE)/'.env')
    for mapping in (values,os.environ):
        for name,value in mapping.items():
            candidate=str(value).strip() if value is not None else ''
            if candidate and (name=='GEMINI_IMAGE' or any(token in name.upper() for token in ('KEY','TOKEN','SECRET','PASSWORD'))):
                text=text.replace(candidate,'[REDACTED]')
    return re.sub(r'(?:sk[-_]|AIza)[A-Za-z0-9_-]{10,}','[REDACTED]',text)[:4000]


def _span(name,folder,**metadata):
    # The optional instrumentation is supplied by the frozen controller. A
    # missing timer does not change model requests, geometry or call budgets.
    if TIMING is None:return nullcontext()
    stage=metadata.pop('stage',name)
    return TIMING.span('gemini.'+stage,kind=name,folder=Path(folder),**metadata)


def _client(key):
    from google import genai
    from google.genai import types
    return genai.Client(api_key=key,http_options=types.HttpOptions(
        timeout=1100000,retry_options=types.HttpRetryOptions(attempts=1)))


def _types():
    from google.genai import types
    return types


def _metadata(response):
    usage=getattr(response,'usage_metadata',None)
    return {
        'returned_model':getattr(response,'model_version',None),
        'returned_model_metadata_available':bool(getattr(response,'model_version',None)),
        'provider_response_id':getattr(response,'response_id',None),
        'usage':usage.model_dump(mode='json') if usage is not None else None,
        'finish_reasons':[str(getattr(c,'finish_reason',None)) for c in (getattr(response,'candidates',None) or [])],
    }


def _validate_model_identity(profile,stage,model,returned):
    field='allowed_returned_art_models' if stage in {'image_generation','raster_seam_edit'} else 'allowed_returned_reasoning_models'
    allowed=profile.get(field,[model])
    if not isinstance(allowed,(list,tuple)) or not allowed or any(not isinstance(item,str) for item in allowed):
        raise ValueError('Explicit purpose-specific Gemini returned-model identity list required: '+field)
    if returned not in allowed:
        raise ValueError('Unexpected Gemini returned model identity for '+stage+': '+str(returned))


def _parts(response):
    for candidate in getattr(response,'candidates',None) or []:
        content=getattr(candidate,'content',None)
        for part in (getattr(content,'parts',None) or []):
            if not getattr(part,'thought',False):yield part


def _start_request(profile,stage,model,folder,request,dispatch):
    """Exactly one durable application dispatch; an uncertain call is terminal."""
    p=_shared();_profile(profile);folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    req=folder/'request.json';ledger=folder/'ledger.json'
    if req.is_file() and p.read(req)!=request:
        raise ValueError('Saved Gemini request differs; preserve the existing stage.')
    if ledger.is_file():
        row=p.read(ledger)
        if row.get('status')!='completed':
            raise RuntimeError('This Gemini stage was already attempted or is uncertain; no duplicate dispatch.')
        _validate_model_identity(profile,stage,model,row.get('returned_model'))
        for path_key,hash_key in row.get('artifact_bindings',[]):
            if not row.get(path_key) or not Path(row[path_key]).is_file() or p.sha(row[path_key])!=row.get(hash_key):
                raise ValueError('Saved Gemini output artifact changed: '+path_key)
        return dict(row,new_dispatches=0,reused=True)
    lock=folder/'.dispatch.lock'
    fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY);os.close(fd)
    try:
        if ledger.exists():raise RuntimeError('Another invocation owns this Gemini stage.')
        guard=getattr(p,'frozen_check',None)
        if callable(guard):guard()
        key,key_name=credential(profile)
        p.write(req,request)
        row=dict(request,status='started',profile=profile['id'],purpose=stage,model=model,requested_model=model,
            api_calls=1,application_dispatches=1,new_dispatches=1,credential_env=key_name,
            endpoint='models.generate_content',transport_retries=0,sdk_total_attempts=1,
            same_provider_only=True,artifact_bindings=[])
        p.write(ledger,row);started=time.monotonic()
        try:
            with _span('api_roundtrip',folder,provider='google',profile=profile['id'],stage=stage,model=model):
                client=_client(key)
                try:response=dispatch(client)
                finally:client.close()
            row.update(_metadata(response))
            _validate_model_identity(profile,stage,model,row.get('returned_model'))
            return response,row
        except Exception as exc:
            row.update(status='failed_or_uncertain',error=safe_error(exc),error_class=type(exc).__name__)
            raise
        finally:
            row['elapsed_seconds']=round(time.monotonic()-started,3);p.write(ledger,row)
    finally:lock.unlink(missing_ok=True)


def _finish_request(folder,row):
    p=_shared();row['status']='completed';p.write(Path(folder)/'ledger.json',row)


def _fail_processing(folder,row,error):
    row.update(status='failed_output_validation',error=safe_error(error),error_class=type(error).__name__)
    _shared().write(Path(folder)/'ledger.json',row)


def text_call(profile,stage,system,prompt,folder,*,images=(),max_tokens=4000):
    """Gemini JSON-mode art direction/review; no alternate-provider path."""
    p=_shared();_profile(profile);folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    prepared=[];bindings=[]
    with _span('preview_preparation',folder,provider='google',profile=profile['id'],stage=stage):
        for index,path in enumerate(images):
            preview,binding=p._preview(path,folder,index);prepared.append(preview);bindings.append(binding)
    request={'profile':profile['id'],'model':profile['reasoning_model'],'stage':stage,
        'system_sha256':hashlib.sha256(system.encode()).hexdigest(),
        'prompt_sha256':hashlib.sha256(prompt.encode()).hexdigest(),'image_bindings':bindings,
        'max_output_tokens':max_tokens,'transport_retries':0,'response_mime_type':'application/json',
        'response_modalities':['TEXT'],'candidate_count':1,'thinking':'LOW'}
    def dispatch(client):
        types=_types()
        content=[types.Part.from_text(text=prompt)]+[
            types.Part.from_bytes(data=path.read_bytes(),mime_type='image/jpeg') for path in prepared]
        return client.models.generate_content(model=profile['reasoning_model'],contents=content,
            config=types.GenerateContentConfig(system_instruction=system,response_modalities=['TEXT'],
                response_mime_type='application/json',candidate_count=1,max_output_tokens=max_tokens,
                thinking_config=types.ThinkingConfig(thinking_level='LOW')))
    result=_start_request(profile,stage,profile['reasoning_model'],folder,request,dispatch)
    if isinstance(result,dict):
        return Path(result['response_path']).read_text(encoding='utf-8'),result
    response,row=result
    try:
        text='\n'.join(getattr(part,'text',None) for part in _parts(response) if getattr(part,'text',None))
        if not text.strip():raise ValueError('Gemini returned no final text.')
        path=folder/'response_text.txt';path.write_text(text,encoding='utf-8')
        (folder/'prompt.txt').write_text(prompt,encoding='utf-8');(folder/'system.txt').write_text(system,encoding='utf-8')
        row.update(response_path=str(path),response_sha256=p.sha(path),
            artifact_bindings=[['response_path','response_sha256']])
        _finish_request(folder,row);return text,row
    except Exception as exc:_fail_processing(folder,row,exc);raise


def _image_call(profile,stage,prompt,images,folder,mapping,extra=None):
    p=_shared();_profile(profile);folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    bindings=[{'source_path':str(Path(path).resolve()),'source_sha256':p.sha(path),'mime_type':'image/png'} for path in images]
    request={'profile':profile['id'],'model':profile['art_model'],'stage':stage,
        'prompt_sha256':hashlib.sha256(prompt.encode()).hexdigest(),'image_bindings':bindings,
        'response_modalities':['IMAGE'],'candidate_count':1,'image_size':'2K',
        'aspect_ratio':mapping['aspect_ratio'],'mapping':mapping,'transport_retries':0,
        'native_mask_supplied':False,**(extra or {})}
    def dispatch(client):
        types=_types()
        return client.models.generate_content(model=profile['art_model'],
            contents=[prompt]+[types.Part.from_bytes(data=Path(path).read_bytes(),mime_type='image/png') for path in images],
            config=types.GenerateContentConfig(response_modalities=['IMAGE'],candidate_count=1,
                image_config=types.ImageConfig(aspect_ratio=mapping['aspect_ratio'],image_size='2K')))
    result=_start_request(profile,stage,profile['art_model'],folder,request,dispatch)
    if isinstance(result,dict):return Path(result['raw_background_path']),result
    response,row=result
    try:
        candidates=[];texts=[]
        for part in _parts(response):
            inline=getattr(part,'inline_data',None)
            if inline is not None and getattr(inline,'data',None):
                candidates.append((getattr(inline,'mime_type',None),inline.data))
            elif getattr(part,'text',None):texts.append(safe_error(part.text))
        row.update(returned_final_images=len(candidates),visible_text=texts)
        if len(candidates)!=1:
            raise ValueError('Expected exactly one non-thought Gemini image; received '+str(len(candidates)))
        mime,data=candidates[0]
        extension={'image/png':'.png','image/jpeg':'.jpg','image/webp':'.webp'}.get(mime)
        if extension is None:raise ValueError('Unsupported Gemini image MIME type: '+str(mime))
        source=folder/('provider_image_01'+extension);source.write_bytes(data)
        raw=folder/'raw_background.png'
        with _span('raster_decode',folder,provider='google',profile=profile['id'],stage=stage):
            with Image.open(BytesIO(data)) as im:
                im.load();returned_size=list(im.size);im.save(raw,format='PNG')
        row.update(provider_image_path=str(source),provider_image_sha256=p.sha(source),
            raw_background_path=str(raw),raw_background_sha256=p.sha(raw),returned_size=returned_size,
            returned_image_mime_type=mime,provider_bytes_preserved=True,
            artifact_bindings=[['provider_image_path','provider_image_sha256'],['raw_background_path','raw_background_sha256']])
        (folder/'prompt.txt').write_text(prompt,encoding='utf-8')
        _finish_request(folder,row);return raw,row
    except Exception as exc:_fail_processing(folder,row,exc);raise


def _guide(path,mapping,paper,target,*,mask=False):
    with Image.open(path) as source:
        source=source.convert('RGB')
        x,y,w,h=mapping['content_rect']
        canvas=Image.new('RGB',tuple(mapping['request_canvas']),'black' if mask else paper)
        canvas.paste(source.resize((w,h),Image.Resampling.NEAREST if mask else Image.Resampling.LANCZOS),(x,y))
        data=BytesIO();canvas.save(data,format='PNG');payload=data.getvalue()
        target=Path(target)
        if target.exists() and target.read_bytes()!=payload:
            raise ValueError('Saved Gemini guide changed: '+str(target))
        if not target.exists():target.write_bytes(payload)


def _cached_result(path,receipt,required):
    p=_shared();path=Path(path)
    if not path.is_file():return None
    result=p.read(path)
    for stem in required:
        file=result.get(stem+'_path');expected=result.get(stem+'_sha256')
        if not file or not expected or not Path(file).is_file() or p.sha(file)!=expected:
            raise ValueError('Saved Gemini normalized artifact changed: '+stem)
    if result.get('requested_model')!=receipt.get('requested_model'):
        raise ValueError('Saved Gemini model binding changed.')
    return dict(result,api_receipt=receipt,new_dispatches=0,reused=True)


def generate_art(profile,info,direction,folder,prompt):
    p=_shared();_profile(profile);folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    mapping=p.provider_canvas(info);paper=direction['palette']['paper_hex']
    with _span('layout_guide_preparation',folder,provider='google',profile=profile['id']):
        guide=folder/'layout_guide.png';_guide(info['guide_path'],mapping,paper,guide)
        geometry=p.layout_geometry(info,mapping)
        import json
        prompt=prompt+'\nMeasured layout (geometry only; never draw this JSON or labels):\n'+json.dumps(geometry,separators=(',',':'))
    raw,receipt=_image_call(profile,'image_generation',prompt,[guide],folder,mapping)
    old=_cached_result(folder/'artwork.json',receipt,('raw_background','native_background'))
    if old is not None:return old
    with _span('raster_normalization',folder,provider='google',profile=profile['id'],stage='image_generation'):
        native=p.normalize_art(raw,mapping,paper,folder)
    result={'status':'completed','profile':profile['id'],'method':profile['method'],'mapping':mapping,
        'requested_model':profile['art_model'],'returned_model':receipt.get('returned_model'),
        'raw_background_path':str(raw),'native_background_path':str(native),'artwork_svg_path':None,
        'raw_background_sha256':p.sha(raw),'native_background_sha256':p.sha(native),'renderer':None,
        'api_receipt':receipt,'svg_code_repair':None,'repair_api_receipt':None,
        'api_calls':receipt.get('api_calls',0),'new_dispatches':receipt.get('new_dispatches',0),
        'image_size':'2K','same_provider_only':True,'native_mask_supplied':False}
    p.write(folder/'artwork.json',result);return result


def repair_art(profile,info,direction,repair,folder):
    p=_shared();_profile(profile);folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    prep=repair['preparation'];seed=Path(prep['seeded_artwork_path']);mask=Path(prep['api_mask_path'])
    mapping=p.provider_canvas(info);paper=direction['palette']['paper_hex'];size=tuple(info['native_canvas'])
    with _span('seam_guide_preparation',folder,provider='google',profile=profile['id']):
        with Image.open(seed) as painting:
            if painting.size!=size:raise ValueError('Seeded painting differs from the native repair canvas.')
        with Image.open(mask) as source:
            if source.size!=size or 'A' not in source.getbands():raise ValueError('Gemini seam guidance requires native-size mask alpha.')
            visible=source.getchannel('A').point(lambda value:255 if value<255 else 0)
        visible_path=folder/'visible_edit_mask.png';buffer=BytesIO();visible.convert('RGB').save(buffer,format='PNG')
        payload=buffer.getvalue()
        if visible_path.exists() and visible_path.read_bytes()!=payload:
            raise ValueError('Saved Gemini visible edit mask changed.')
        if not visible_path.exists():visible_path.write_bytes(payload)
        seed_guide=folder/'seeded_edit_guide.png';mask_guide=folder/'editable_region_guide.png'
        _guide(seed,mapping,paper,seed_guide);_guide(visible_path,mapping,paper,mask_guide,mask=True)
    import json
    prompt=('Edit the first supplied watercolor painting only along the WHITE seam regions of the second binary guide. '
        'BLACK regions are protected. This second image is an editing guide, never an object to draw. '
        'Integrate the preseeded parchment edges with organic deckled watercolor pigment, delicate thematic foliage outside reading cores, '
        'and a continuous surrounding scene. Preserve clean interiors and passing scenery. ZERO text, numbers, charts, UI borders, '
        'whitening halos or cut-off figures. Return one complete opaque edited painting with identical framing. '
        'Do not copy the black/white mask. Theme: '+json.dumps(direction,ensure_ascii=False))
    raw,receipt=_image_call(profile,'raster_seam_edit',prompt,[seed_guide,mask_guide],folder,mapping,
        extra={'semantic_mask_guidance':True,'native_mask_supplied':False,'exact_seam_composite_required':True,
            'seeded_artwork_sha256':p.sha(seed),'api_mask_sha256':p.sha(mask),'visible_edit_mask_sha256':p.sha(visible_path)})
    old=_cached_result(folder/'repair_artwork.json',receipt,('artwork','raw_artwork','seeded_artwork','api_mask'))
    if old is not None:return old
    with _span('raster_normalization',folder,provider='google',profile=profile['id'],stage='raster_seam_edit'):
        candidate=p.normalize_art(raw,mapping,paper,folder)
    result={'status':'completed','artwork_path':str(candidate),'artwork_sha256':p.sha(candidate),
        'raw_artwork_path':str(raw),'raw_artwork_sha256':p.sha(raw),'artwork_svg_path':None,
        'api_calls':receipt.get('api_calls',0),'new_dispatches':receipt.get('new_dispatches',0),'api_receipt':receipt,
        'purpose':'raster_seam_edit','requested_model':profile['art_model'],'returned_model':receipt.get('returned_model'),
        'seeded_artwork_path':str(seed),'seeded_artwork_sha256':p.sha(seed),
        'api_mask_path':str(mask),'api_mask_sha256':p.sha(mask),'mapping':mapping,
        'preparation_sha256':p.digest(prep),
        'visible_edit_mask':{'visible_mask_path':str(visible_path),'visible_mask_sha256':p.sha(visible_path),
            'semantics':'white=editable (original alpha<255), black=protected (alpha255)',
            'binary_visualization_only':True,'exact_feathered_mask_preserved_for_cpu':True},
        'native_mask_supplied':False,'semantic_mask_guidance':True,'exact_seam_composite_required':True,
        'mask_enforcement':'prompt approximation at provider; exact original mask applied by CPU afterward',
        'full_page_regeneration':False,'same_provider_only':True}
    p.write(folder/'repair_artwork.json',result);return result
