"""One unattended controller: upload -> measured decoration -> validated export."""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import traceback
import zipfile

HERE=Path(__file__).resolve().parent
WORKSPACE=HERE.parents[2]
GENERALIZED=HERE.parent/'generalized_template_fit'
sys.path.insert(0,str(GENERALIZED));sys.path.insert(0,str(HERE))
import intake

VERSION='automatic-decoration-v1'
POLICY=GENERALIZED/'standard_policy.json'
FINAL_NAMES=('final_infographic.png','final_infographic.svg','fit_plan.json',
             'validation_report.json','browser_validation.json','independent_pixel_validation.json')

def now():return datetime.now(timezone.utc).isoformat()
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.writing')
    temp.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')
    os.replace(temp,path)

def safe_message(error):
    text=str(error)
    for key in ('OPENAI_API_KEY','OPENAI_ADMIN_KEY','HF_TOKEN'):
        value=os.getenv(key)
        if value:text=text.replace(value,'[REDACTED]')
    text=re.sub(r'(?:sk[-_]|hf_)[A-Za-z0-9_-]{8,}','[REDACTED]',text)
    return text[:6000]

class Services:
    """Existing model stages plus reusable native/validation adapters."""
    def prepare(self,packet,folder,policy):
        import native_layout
        native_layout.prepare_packet(packet['source_svg'],folder,layout_path=packet['layout_path'],policy=policy)
        source,plan=native_layout.load_source(folder)
        return dict(source=source,plan=plan,folder=folder,blueprint=folder/'blueprint/layout_blueprint.png')

    def direction(self,folder,prepared,allow_paid):
        from art_direction import prepare_direction
        folder.mkdir(parents=True,exist_ok=True)
        destination=folder/'layout_blueprint.png'
        if not destination.exists():shutil.copyfile(prepared['blueprint'],destination)
        return prepare_direction(folder,prepared['source'],prepared['plan'],allow_paid=allow_paid)

    def retry_prompt(self,folder,prepared,failure):
        from art_direction import compile_prompt
        context=read(folder/'art_direction_context.json');spec=read(folder/'art_direction.json')
        target=folder/'art_prompt_retry.txt'
        failed_component=next((r.get('component_id') for r in failure.get('failures',[]) if r.get('component_id')),None)
        report={'fit_report':{'component':failed_component,'measured_failure':failure}}
        prompt=compile_prompt(spec,context,fit_failure=report)
        source=prepared['source'];budgets=[]
        for row in prepared['plan']:
            component=next(c for c in source.components if c.id==row['component_id'])
            x,y,w,h=row['box']
            budgets.append(dict(role=component.role,component_id=component.id,
                original_anchor_percent=[round(v/d*100,3) for v,d in zip((x,y,w,h),(source.width,source.height,source.width,source.height))],
                complete_blueprint_width_percent=round(w/source.width*100,3),
                complete_blueprint_height_percent=round(h/source.height*100,3)))
        prompt+='''\nAUTOMATIC MEASURED CAPACITY FEEDBACK:
The prior page failed automated fitting or validation. Preserve the complete connected quiet reading capacity of every blueprint region below. These are internal usable dimensions: organic edges, foliage, shadows and decorative trim belong outside the reading footprint. Do not replace broad required reading regions with narrow central cards. Keep each region near its supplied anchor and put illustration only into the remaining source-derived pockets. Never print these identifiers or percentages. Do not add text, numbers, chart marks, fake axes, white cover-up plates or whitening halos. Repaint the entire coherent page, retaining generous clean materials for all original content.
'''+json.dumps(budgets,indent=2)
        if target.exists() and target.read_text(encoding='utf-8')!=prompt:
            raise ValueError('Saved retry instructions changed; prior paid work is preserved.')
        if not target.exists():target.write_text(prompt,encoding='utf-8')
        write(folder/'retry_capacity.json',dict(automatic=True,source='Verified structural blueprint and failed CPU report',regions=budgets))
        return target

    def generate(self,folder,prepared,prompt,attempt,allow_paid):
        from image_backend import generate_page
        source=prepared['source']
        return generate_page(folder,prepared['blueprint'],prompt,(source.width,source.height),allow_paid=allow_paid,attempt=attempt)

    def ocr(self,path):
        from report import ocr
        return ocr(path)

    def fit(self,artwork,prepared,folder,policy,relaxation):
        import native_layout
        return native_layout.fit_artwork(artwork,prepared['folder'],folder,relaxation=relaxation,
            policy=policy,allow_relaxation=relaxation==.1)

    def sync(self,source_svg,fit,folder,artwork,target):
        import validation
        return validation.synchronize_ink(source_svg,fit,folder,artwork,target_ratio=target)

    def validate(self,folder,source_svg,artwork):
        import validation
        return validation.validate_fit(folder,source_svg,artwork)

def _passed(report):return report.get('passed') is True or report.get('status')=='passed'

def _cache_valid(output,manifest):
    try:
        required={'report.json','final/final_infographic.png','final/final_infographic.svg','final/validation_report.json'}
        return manifest.get('status')=='completed' and required.issubset(manifest['files']) and all(
            (output/name).resolve().is_relative_to(output) and (output/name).is_file() and
            sha(output/name)==row['sha256'] for name,row in manifest['files'].items())
    except (KeyError,TypeError,OSError):return False

def _next_folder(base):
    if not base.exists():return base
    index=2
    while base.with_name(base.name+f'_revision_{index:03d}').exists():index+=1
    return base.with_name(base.name+f'_revision_{index:03d}')

def _export(output,selected,artwork,report,history):
    final=output/'final'
    if final.exists():raise ValueError('An incomplete final export already exists; prior artifacts were preserved.')
    staging=output/'final_staging'
    if staging.exists():staging=_next_folder(staging)
    staging.mkdir()
    for name in FINAL_NAMES:
        path=selected/name
        if not path.is_file():raise ValueError('Validated output is missing '+name)
        shutil.copyfile(path,staging/name)
    shutil.copyfile(artwork,staging/'artwork.png')
    for extra in ('chromium_outline_masks','chromium_outline_masks_v2','browser'):
        if (selected/extra).is_dir():shutil.copytree(selected/extra,staging/extra)
    staging.rename(final)
    report.update(status='completed',final_exported=True,selected_fit=selected.relative_to(output).as_posix(),
        original_artwork_unchanged_during_composition=True,human_aesthetic_approval_claimed=False)
    write(output/'report.json',report)
    eligible=[output/'report.json',output/'run_request.json',output/'history.json']
    eligible.extend(p for p in final.rglob('*') if p.is_file())
    for folder in ('intake','prepared','art_direction','artwork'):
        eligible.extend(p for p in (output/folder).rglob('*') if p.is_file() and p.suffix.lower() in {'.json','.txt','.svg','.png','.log'})
    for folder in output.glob('fit_*'):
        eligible.extend(p for p in folder.rglob('*') if p.is_file() and p.suffix.lower() in {'.json','.log'})
    eligible=sorted(set(p for p in eligible if p.is_file()))
    mime={'.png':'image/png','.svg':'image/svg+xml','.json':'application/json','.txt':'text/plain','.log':'text/plain'}
    files={p.relative_to(output).as_posix():dict(sha256=sha(p),mime_type=mime.get(p.suffix,'application/octet-stream'),label=p.name) for p in eligible}
    manifest=dict(schema='riskscribe.automatic_exports.v1',status='completed',files=files,contains_credentials=False)
    archive=output/'result_bundle.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for p in eligible:z.write(p,p.relative_to(output).as_posix())
        z.writestr('manifest.json',json.dumps(manifest,indent=2))
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:raise ValueError('The result archive failed its CRC check.')
    files['result_bundle.zip']=dict(sha256=sha(archive),mime_type='application/zip',label='Complete result')
    write(output/'manifest.json',manifest)
    return [dict(label=label,path=path,mime_type=files[path]['mime_type']) for label,path in
        [('PNG','final/final_infographic.png'),('SVG','final/final_infographic.svg'),('Report','report.json'),('Complete result','result_bundle.zip')]]

def run_job(input_path,output,*,allow_paid=False,artworks=None,registry=None,scaffold=None,
            policy_path=POLICY,services=None,capacity_only=False):
    output=Path(output).resolve();input_path=Path(input_path).resolve();policy_path=Path(policy_path).resolve()
    output.mkdir(parents=True,exist_ok=True);services=services or Services();history=[]
    status=dict(schema='riskscribe.automatic_status.v1',status='queued',stage='queued',message='Queued',
        updated_at=now(),final_exported=False,files=[],errors=[],attempt=0)
    def emit(stage,message,**extra):
        status.update(status=stage,stage=stage,message=message,updated_at=now(),**extra)
        write(output/'status.json',status);print(json.dumps(dict(stage=stage,message=message,**extra)),flush=True)
    def record(stage,**extra):
        history.append(dict(stage=stage,time=now(),**extra));write(output/'history.json',history)
    try:
        request=dict(schema='riskscribe.automatic_request.v1',version=VERSION,input_sha256=intake.sha(input_path),
            policy_sha256=sha(policy_path),artwork_replay_sha256=[sha(p) for p in (artworks or [])],
            allowed_models=dict(art_direction='gpt-5.4-2026-03-05',artwork='gpt-image-2'),
            maximum_image_jobs=2,maximum_font_floor_relaxation=.1,automatic=True)
        saved=output/'run_request.json'
        if saved.exists() and read(saved)!=request:
            raise intake.InputError('run_inputs_changed','This run belongs to different input or settings. Earlier artifacts were preserved.')
        if not saved.exists():write(saved,request)
        completed=output/'manifest.json'
        if completed.exists():
            if not _cache_valid(output,read(completed)):
                raise intake.InputError('completed_artifact_changed','A completed result changed or is missing. It will not be silently replaced.')
            previous=read(output/'status.json') if (output/'status.json').exists() else status
            status.update(previous);status.update(status='completed',stage='completed',message='The decorated draft is ready.',
                final_exported=True,errors=[],cache_reused=True,updated_at=now())
            write(output/'status.json',status);return status
        if (output/'history.json').exists():history=read(output/'history.json')
        emit('preparing','Reading the upload and checking its content.')
        packet=intake.ingest(input_path,output/'intake',registry,scaffold)
        policy=read(policy_path)
        if packet['route']=='verified_native':
            return _run_legacy(packet,output,policy_path,allow_paid,artworks,capacity_only,emit,record,status)
        prepared=services.prepare(packet,output/'prepared',policy)
        source=prepared['source'];source_svg=Path(source.path)
        record('preparing',route=packet['route'],source_sha256=source.digest,canvas=[source.width,source.height])
        if capacity_only or not allow_paid and not artworks:
            emit('preflight_ready','Input and blueprint are ready. No model calls were made.',final_exported=False)
            write(output/'report.json',dict(status='preflight_ready',automatic=True,paid_calls=0,input=packet))
            return status
        direction=output/'art_direction';art_folder=output/'artwork';art_folder.mkdir(exist_ok=True)
        if not artworks:
            emit('art_direction','Creating the topic-specific art direction.')
            directed=services.direction(direction,prepared,allow_paid)
            record('art_direction',model=directed.get('model_requested'),receipt_status=directed.get('status'))
        last=None;selected=None;used_art=None;used_relaxation=0.
        attempts=min(2,len(artworks)) if artworks else 2
        for attempt in range(1,attempts+1):
            if artworks:
                art=Path(artworks[attempt-1]).resolve()
                record('artwork_replay',attempt=attempt,path=str(art),sha256=sha(art),new_model_calls=0)
            else:
                prompt=direction/'art_prompt.txt' if attempt==1 else services.retry_prompt(direction,prepared,last or {})
                emit('generating_artwork','Painting the complete illustrated page.' if attempt==1 else 'Regenerating with stronger measured reading capacity.',attempt=attempt)
                generated=services.generate(art_folder,prepared,prompt,attempt,allow_paid)
                if generated.get('status')!='completed':raise RuntimeError('Artwork generation did not complete.')
                art=Path(generated['artwork_path']);record('generating_artwork',attempt=attempt,sha256=sha(art),model=generated.get('model_requested'))
            emit('validating','Checking generated artwork for unwanted lettering.',attempt=attempt)
            artwork_check=services.ocr(art);write(art_folder/f'artwork_ocr_{attempt:02d}.json',artwork_check)
            if artwork_check.get('status')!='passed':
                last=dict(status='failed',reason='generated_artwork_contains_possible_text',artwork_ocr=artwork_check)
                record('artwork_rejected',attempt=attempt,report=last);continue
            relaxations=(0.,.1) if attempt==2 else (0.,)
            for relaxation in relaxations:
                label=f'fit_{attempt:02d}'+('_font_reduction' if relaxation else '')
                fit=_next_folder(output/label)
                emit('fitting','Fitting every native block to the painted reading surfaces.',attempt=attempt,minimum_font_floor_relaxation=relaxation)
                fitted=services.fit(art,prepared,fit,policy,relaxation)
                record('fitting',attempt=attempt,relaxation=relaxation,report=fitted,folder=fit.relative_to(output).as_posix())
                if not _passed(fitted):last=fitted;continue
                # All automatic ink attempts are relative to the same original
                # source fit: font reductions and color changes never compound.
                for color_attempt,target in enumerate((6.,9.,15.),1):
                    synced=_next_folder(output/f'{label}_contrast_{color_attempt:02d}')
                    emit('contrast','Synchronizing native ink with the painted paper.',attempt=attempt)
                    sync_report=services.sync(source_svg,fit,synced,art,target)
                    record('contrast',attempt=attempt,target_ratio=target,folder=synced.relative_to(output).as_posix(),report=sync_report)
                    if not _passed(sync_report):last=sync_report;continue
                    emit('validating','Checking original content, chart values, geometry and final rendered contrast.',attempt=attempt)
                    verified=services.validate(synced,source_svg,art)
                    record('validating',attempt=attempt,folder=synced.relative_to(output).as_posix(),report=verified)
                    if _passed(verified):selected=synced;used_art=art;used_relaxation=relaxation;break
                    last=verified
                    if verified.get('retryable_ink_only') is not True:break
                if selected is not None:break
            if selected is not None:break
        if selected is None:
            report=dict(status='failed',reason='No candidate passed all automatic checks.',last_failure=last,
                source_content_dropped=False,final_exported=False,manual_intervention_requested=False,
                completed_image_jobs=0 if artworks else len(read(art_folder/'image_calls.json')) if (art_folder/'image_calls.json').exists() else 0)
            write(output/'report.json',report)
            emit('failed','No candidate passed every check. The failure report is available.',errors=[report],final_exported=False)
            return status
        emit('exporting','Exporting the validated PNG, SVG and report.')
        report=dict(schema='riskscribe.automatic_result.v1',automatic=True,source_input=packet,
            route=packet['route'],canvas=[source.width,source.height],
            source_wording_and_records_locked=True,manual_per_case_edits=False,manual_intervention_requested=False,
            minimum_font_floor_relaxation=used_relaxation,artwork_replay=bool(artworks),
            image_jobs=0 if artworks else len(read(art_folder/'image_calls.json')),
            maximum_image_jobs=2,model_fallback_used=False,validation_report=str(selected/'independent_pixel_validation.json'))
        files=_export(output,selected,used_art,report,history)
        emit('completed','The decorated draft is ready.',files=files,final_exported=True)
        return status
    except Exception as error:
        code=getattr(error,'code',None)
        unsupported=isinstance(error,intake.InputError) or type(error).__name__=='InputContractError'
        detail=dict(code=code or type(error).__name__,message=safe_message(error))
        report=dict(status='unsupported' if unsupported else 'failed',stage=status['stage'],error=detail,
            final_exported=False,source_content_dropped=False,manual_intervention_requested=False)
        error_path=output/('error_report.json' if (output/'manifest.json').exists() or (output/'final').exists() else 'report.json')
        if error_path.name=='error_report.json' and error_path.exists():error_path=_next_folder(error_path)
        write(error_path,report)
        emit(report['status'],detail['message'],errors=[detail],final_exported=False,
            failure_report=error_path.relative_to(output).as_posix())
        return status

def _run_legacy(packet,output,policy_path,allow_paid,artworks,capacity_only,emit,record,status):
    """Route the original verified SVG packet format without per-case setup."""
    from standard_pipeline import run_job as standard_run
    # Intake is an upload boundary. Do not let old source_contract/INPUT_MANIFEST
    # provenance links cause the internal adapter to search arbitrary host paths.
    # Only copied source, registry, geometry and explicit encoding data are used.
    isolated=output/'verified_inputs';isolated.mkdir(exist_ok=True)
    source=Path(packet['source_svg']);local_source=isolated/'source.svg'
    local_registry=isolated/'immutable_registry.json'
    for src,dst in ((source,local_source),(Path(packet['registry']),local_registry)):
        if dst.exists() and dst.read_bytes()!=src.read_bytes():raise ValueError('Saved verified inputs changed.')
        if not dst.exists():shutil.copyfile(src,dst)
    for name in ('render_manifest.json','llm_decoration_plan.json'):
        origin=source.with_name(name)
        if origin.is_file() and not (isolated/name).exists():shutil.copyfile(origin,isolated/name)
    local_scaffold=None
    if packet.get('scaffold'):
        local_scaffold=isolated/'step5_scaffold_binding.json'
        if not local_scaffold.exists():shutil.copyfile(packet['scaffold'],local_scaffold)
    emit('fitting' if artworks else 'generating_artwork','Running the verified native SVG workflow.')
    result=standard_run(local_source,local_registry,output/'verified_workflow',
        policy_path=policy_path,scaffold=local_scaffold,allow_paid=allow_paid,
        artwork=artworks[0] if artworks else None,screen_only=capacity_only or not allow_paid and not artworks)
    record('verified_workflow',report=result)
    if result['status']=='capacity_ready':emit('preflight_ready','Input and blueprint are ready. No model calls were made.');return status
    if result['status']!='validated_draft':
        write(output/'report.json',dict(status='failed',reason='Native workflow did not pass validation.',details=result))
        emit('failed','No candidate passed every check. The failure report is available.',errors=[result]);return status
    src=output/'verified_workflow/final';dst=output/'final';shutil.copytree(src,dst)
    report=dict(status='completed',automatic=True,route=packet['route'],source_input=packet,
        validation=result,final_exported=True,manual_per_case_edits=False,artwork_replay=bool(artworks))
    write(output/'report.json',report)
    eligible=[output/'report.json',output/'run_request.json',output/'history.json',*[p for p in dst.rglob('*') if p.is_file()]]
    files={p.relative_to(output).as_posix():dict(sha256=sha(p),mime_type='image/png' if p.suffix=='.png' else 'image/svg+xml' if p.suffix=='.svg' else 'application/json',label=p.name) for p in eligible}
    with zipfile.ZipFile(output/'result_bundle.zip','w',zipfile.ZIP_DEFLATED) as z:
        for p in eligible:z.write(p,p.relative_to(output).as_posix())
    files['result_bundle.zip']=dict(sha256=sha(output/'result_bundle.zip'),mime_type='application/zip',label='Complete result')
    write(output/'manifest.json',dict(schema='riskscribe.automatic_exports.v1',status='completed',files=files))
    emit('completed','The decorated draft is ready.',final_exported=True,files=[dict(label=label,path=path,mime_type=files[path]['mime_type']) for label,path in
        [('PNG','final/final_infographic.png'),('SVG','final/final_infographic.svg'),('Report','report.json'),('Complete result','result_bundle.zip')]])
    return status

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True);parser.add_argument('--output',type=Path)
    parser.add_argument('--registry',type=Path);parser.add_argument('--scaffold',type=Path)
    parser.add_argument('--policy',type=Path,default=POLICY);parser.add_argument('--allow-paid',action='store_true')
    parser.add_argument('--capacity-only',action='store_true');parser.add_argument('--artwork',type=Path,action='append',help='CPU replay/testing only; never an automatic model fallback.')
    args=parser.parse_args(argv)
    output=args.output or WORKSPACE/'engine/outputs/automatic_decoration_runs'/('run_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ'))
    status=run_job(args.input,output,allow_paid=args.allow_paid,artworks=args.artwork,
        registry=args.registry,scaffold=args.scaffold,policy_path=args.policy,capacity_only=args.capacity_only)
    print(json.dumps(status,indent=2))
    return 0 if status['status'] in {'completed','preflight_ready'} else 2

if __name__=='__main__':raise SystemExit(main())
