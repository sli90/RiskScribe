"""Blueprint -> full illustrated page -> observed-surface native reflow."""
from __future__ import annotations
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import time
from PIL import Image,ImageChops
import engine as e
from source_adapter import adapt_source,reload_source
from art_direction import prepare_direction,build_context,compile_prompt
from image_backend import generate_page
from surface_detection import detect_surfaces,serializable_detection
import reflow

HERE=Path(__file__).resolve().parent
FINAL_FILES=('final_infographic.svg','final_infographic.png','fit_plan.json',
             'validation_report.json','browser_validation.json','artwork.png')


def _content_scope(output,source_audit=None):
    if source_audit is None:
        path=Path(output)/'source/SOURCE_ADAPTER.json'
        source_audit=e.read(path) if path.exists() else {}
    registry=Path(output)/'source/immutable_registry.json'
    bindings=e.read(registry).get('content_bindings',[]) if registry.exists() else []
    draft=(source_audit.get('contains_unreviewed_requirement_draft') is True or
           any('draft' in str(row.get('provenance_class','')).lower() or
               'requirement_derived' in str(row.get('provenance_class','')).lower() for row in bindings))
    return dict(contains_unreviewed_requirement_draft=draft,content_review_required=draft,
        content_authority=('Locked requirement-derived concept draft; not independently validated safety guidance.'
                           if draft else 'Locked native wording and canonical records; no new factual review claimed.'))


def choose_fit_folder(output,number):
    """Preserve every earlier fit and OCR receipt when doing CPU-only replay."""
    base=Path(output)/f'fit_attempt_{number:02d}'
    if not base.exists() or not any(base.iterdir()):return base
    indices=[int(path.name.split('_')[-1]) for path in base.glob('revision_*')
             if path.is_dir() and path.name.split('_')[-1].isdigit()]
    return base/f'revision_{max([1,*indices])+1:03d}'


def _blueprint_receipt(blueprint,source,request):
    receipt=dict(schema='riskscribe.standard_preflight_receipt.v2',source_sha256=source.digest,
        registry_sha256=source.registry_hash,scaffold_sha256=getattr(source,'scaffold_hash',None),
        policy_sha256=request['policy_sha256'])
    for name,key in (('preflight_plan.json','plan_sha256'),('layout_blueprint.svg','svg_sha256'),
        ('layout_blueprint.png','png_sha256'),('validation_report.json','validation_sha256'),
        ('capacity_report.json','capacity_sha256')):
        receipt[key]=e.sha((blueprint/name).read_bytes())
    return receipt


def _selected_proof(output,source,policy,status):
    output=Path(output).resolve();final=output/'final'
    selected=Path(status['selected_fit']).resolve()
    if not selected.is_relative_to(output):raise ValueError('Selected fit is outside the experiment.')
    for name in FINAL_FILES:
        if not (final/name).is_file():raise ValueError('Final output is incomplete: '+name)
    validation=e.read(final/'validation_report.json');browser=e.read(final/'browser_validation.json')
    if validation.get('passed') is not True or browser.get('passed') is not True:
        raise ValueError('Final native validation and browser validation must both pass.')
    if (validation.get('source_sha256')!=source.digest or validation.get('source_unchanged') is not True or
        validation.get('canonical_wording_and_reading_order_preserved') is not True or
        validation.get('artwork_unchanged') is not True):
        raise ValueError('Final validation lacks unchanged source/wording/artwork proof.')
    if e.sha(source.path.read_bytes())!=source.digest:raise ValueError('Locked native source changed.')
    registry=source.path.with_name('immutable_registry.json')
    if not registry.is_file() or e.sha(registry.read_bytes())!=source.registry_hash:
        raise ValueError('Locked local registry changed.')
    artwork_hash=e.sha((final/'artwork.png').read_bytes())
    if validation.get('artwork_source_sha256')!=artwork_hash:
        raise ValueError('Final artwork differs from the validated, unmodified artwork.')
    for name in FINAL_FILES[:-1]:
        if not (selected/name).is_file() or e.sha((selected/name).read_bytes())!=e.sha((final/name).read_bytes()):
            raise ValueError('Final file differs from its selected fit evidence: '+name)
    geometry=selected/'browser/geometry.json';rendered=selected/'browser/rendered.png'
    if not geometry.is_file() or not rendered.is_file():raise ValueError('Final browser evidence is incomplete.')
    measured=e.read(geometry)
    if measured.get('source_svg_sha256')!=e.sha((final/'final_infographic.svg').read_bytes()):
        raise ValueError('Browser geometry belongs to a different SVG.')
    if measured.get('canvas')!=[source.width,source.height]:raise ValueError('Browser evidence changed canvas.')
    with Image.open(rendered) as one,Image.open(final/'final_infographic.png') as two:
        if one.size!=two.size or ImageChops.difference(one.convert('RGB'),two.convert('RGB')).getbbox():
            raise ValueError('Final PNG differs from the actual browser export.')
    plan=e.read(final/'fit_plan.json')
    with Image.open(final/'artwork.png') as image:
        expected=e.raw(reflow.compose(source,plan,image.convert('RGB')))
    if e.sha(expected)!=e.sha((final/'final_infographic.svg').read_bytes()):
        raise ValueError('Final SVG does not match its locked native plan and artwork.')
    ocr=None
    for parent in (selected,*selected.parents):
        if not parent.is_relative_to(output):break
        candidate=parent/'artwork_ocr.json'
        if candidate.is_file():ocr=candidate;break
    if ocr is None or e.read(ocr).get('status')!='passed':raise ValueError('Selected artwork has no passing OCR receipt.')
    reduction=status.get('minimum_font_reduction_used') is True
    if bool(validation.get('minimum_font_reduction_used'))!=reduction:
        raise ValueError('Final font-reduction status differs from the selected validation.')
    evidence=[geometry,rendered,ocr,*[selected/name for name in FINAL_FILES[:-1]],source.path,registry,
              output/'policy.json',output/'run_request.json']
    if (source.path.parent/'SOURCE_ADAPTER.json').is_file():evidence.append(source.path.parent/'SOURCE_ADAPTER.json')
    return dict(files={path.relative_to(output).as_posix():e.sha(path.read_bytes())
                       for path in [*[final/name for name in FINAL_FILES],*evidence]},
        source_sha256=source.digest,registry_sha256=source.registry_hash,
        input_policy_sha256=e.read(output/'run_request.json')['policy_sha256'],
        policy_file_sha256=e.sha((output/'policy.json').read_bytes()),
        fitting_policy_sha256=e.sha(e.canonical(reflow.relaxed_policy(policy) if reduction else policy)),
        content_provenance=_content_scope(output),selected_fit=str(selected))


def write_final_receipt(output,source,policy,status):
    """Certify existing final artifacts using local evidence only; no models."""
    output=Path(output).resolve();proof=_selected_proof(output,source,policy,status)
    receipt=dict(schema='riskscribe.standard_final_receipt.v1',passed=True,**proof,
        status_snapshot={**status,**proof['content_provenance']},
        certification='Local source/registry, selected plan, strict reports and actual browser pixels; not aesthetic approval.',
        remote_calls=0)
    e.write(output/'final_receipt.json',receipt);return receipt


def verify_final_receipt(output,source,policy):
    output=Path(output).resolve();path=output/'final_receipt.json';issues=[]
    if not path.is_file():return dict(passed=False,issues=['Final hash receipt is missing.'])
    try:
        receipt=e.read(path)
        if receipt.get('passed') is not True:issues.append('Final receipt does not report a passing certification.')
        if receipt.get('source_sha256')!=source.digest or receipt.get('registry_sha256')!=source.registry_hash:
            issues.append('Final receipt belongs to different locked inputs.')
        for name,digest in receipt.get('files',{}).items():
            file=(output/name).resolve()
            if not file.is_relative_to(output) or not file.is_file() or e.sha(file.read_bytes())!=digest:
                issues.append('Final evidence changed or is missing: '+name)
        if not all('final/'+name in receipt.get('files',{}) for name in FINAL_FILES):
            issues.append('Final receipt does not cover all required final artifacts.')
        if not issues:
            fresh=_selected_proof(output,source,policy,receipt['status_snapshot'])
            for key in ('source_sha256','registry_sha256','input_policy_sha256','policy_file_sha256','fitting_policy_sha256'):
                if fresh[key]!=receipt.get(key):issues.append('Final cached proof changed: '+key)
            if fresh['files']!=receipt.get('files'):issues.append('Final receipt does not match its complete selected evidence.')
            if fresh['content_provenance']!=receipt.get('content_provenance'):
                issues.append('Final source provenance differs from its receipt.')
        return dict(passed=not issues,issues=issues,status=receipt.get('status_snapshot'))
    except (ValueError,KeyError,TypeError,OSError) as error:
        return dict(passed=False,issues=['Final cached proof is invalid: '+str(error)])


def prepare_job(source_path,registry,output,policy_path=HERE/'standard_policy.json',scaffold=None):
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=True)
    source_path=Path(source_path).resolve();registry=Path(registry).resolve();policy_path=Path(policy_path).resolve()
    request=dict(source=str(source_path),source_sha256=e.sha(source_path.read_bytes()),
        registry=str(registry),registry_sha256=e.sha(registry.read_bytes()),
        policy_sha256=e.sha(policy_path.read_bytes()),scaffold=str(Path(scaffold).resolve()) if scaffold else None,
        architecture='blueprint_full_page_surface_reflow',image_model='gpt-image-2')
    if scaffold:request['scaffold_sha256']=e.sha(Path(scaffold).read_bytes())
    request_path=output/'run_request.json'
    if request_path.exists():
        previous=e.read(request_path)
        comparison={key:value for key,value in request.items() if key!='scaffold_sha256' or key in previous}
        if previous!=comparison:raise ValueError('Run inputs changed; use a fresh output directory.')
    policy=e.read(policy_path);saved_policy=output/'policy.json'
    if saved_policy.exists() and e.read(saved_policy)!=policy:raise ValueError('Saved nominal policy changed; preserve this run.')
    if not saved_policy.exists():e.write(saved_policy,policy)
    native=output/'source'
    if native.exists():source=reload_source(native);source_audit=e.read(native/'SOURCE_ADAPTER.json')
    else:source,source_audit=adapt_source(source_path,registry,native,scaffold=scaffold)
    if scaffold and getattr(source,'scaffold_hash',None)!=request['scaffold_sha256']:
        raise ValueError('Selected scaffold changed from the verified local source packet.')
    e.write(request_path,request)
    blueprint=output/'blueprint';blueprint.mkdir(exist_ok=True)
    capacity_failure=None
    if (blueprint/'preflight_plan.json').exists():
        plan=e.read(blueprint/'preflight_plan.json');capacity=e.read(blueprint/'capacity_report.json')
        receipt_path=blueprint/'preflight_receipt.json'
        receipt=e.read(receipt_path) if receipt_path.exists() else {}
        valid=(blueprint/'validation_report.json').exists() and e.read(blueprint/'validation_report.json').get('passed') is True
        valid=valid and receipt.get('source_sha256')==source.digest and receipt.get('policy_sha256')==request['policy_sha256']
        valid=valid and receipt.get('registry_sha256',source.registry_hash)==source.registry_hash
        valid=valid and receipt.get('scaffold_sha256',getattr(source,'scaffold_hash',None))==getattr(source,'scaffold_hash',None)
        for filename,key in (('preflight_plan.json','plan_sha256'),('layout_blueprint.svg','svg_sha256'),
                             ('layout_blueprint.png','png_sha256'),('validation_report.json','validation_sha256'),
                             ('capacity_report.json','capacity_sha256')):
            path=blueprint/filename
            if key in receipt or filename in ('preflight_plan.json','layout_blueprint.svg','layout_blueprint.png'):
                valid=valid and path.is_file() and receipt.get(key)==e.sha(path.read_bytes())
        if valid:
            current=reflow.validate(source,plan,policy)
            e.write(blueprint/'cache_validation_report.json',current)
            valid=current.get('passed') is True
            if valid:e.write(receipt_path,_blueprint_receipt(blueprint,source,request))
        if not valid:
            plan=None;capacity_failure='cached_blueprint_validation_or_hash_failed'
            e.write(blueprint/'cache_failure.json',dict(status='failed',reason=capacity_failure,
                original_capacity_report='capacity_report.json',original_artifacts_preserved=True,
                paid_work_started=False,source_content_dropped=False))
    else:
        capacity,plan=reflow.preflight(source,policy);e.write(blueprint/'capacity_report.json',capacity)
        if plan is not None:
            validation=reflow.validate(source,plan,policy);e.write(blueprint/'validation_report.json',validation)
            if not validation['passed']:
                plan=None;capacity_failure='strict_blueprint_validation_failed'
                e.write(blueprint/'capacity_failure.json',dict(status='failed',reason=capacity_failure,
                    original_capacity_report='capacity_report.json',validation_report='validation_report.json',
                    paid_work_started=False,source_content_dropped=False))
            else:
                e.write(blueprint/'preflight_plan.json',plan)
                svg=reflow.compose(source,plan);(blueprint/'layout_blueprint.svg').write_bytes(e.raw(svg))
                e.raster(svg,source.width,source.height).convert('RGB').save(blueprint/'layout_blueprint.png')
                e.write(blueprint/'preflight_receipt.json',_blueprint_receipt(blueprint,source,request))
    contract=dict(schema='riskscribe.standard_blueprint_contract.v1',source=source_audit,
        canvas=[source.width,source.height],canonical_record_count=sum(len(c.chart['records']) for c in source.components if c.chart),
        component_count=len(source.components),complete_prose_wording=[p['text'] for c in source.components if not c.chart for p in c.paragraphs],
        chart_types=[c.chart['kind'] for c in source.components if c.chart],
        blueprint_is_approximate_structural_guidance=True,artwork_has_no_data_authority=True,
        template_specific_coordinates_used=False,old_generated_backgrounds_reused=False,
        content_provenance=_content_scope(output,source_audit))
    e.write(output/'blueprint_contract.json',contract)
    if plan is None:
        e.write(output/'pipeline_status.json',dict(status='no_usable_layout_capacity',paid_work_started=False,
            source_content_dropped=False,reason=capacity_failure or capacity.get('reason','no_feasible_capacity'),
            capacity_report=('blueprint/cache_failure.json' if capacity_failure and capacity_failure.startswith('cached_') else
                             'blueprint/capacity_failure.json' if capacity_failure else 'blueprint/capacity_report.json'),
            **_content_scope(output,source_audit)))
    return source,policy,plan


def _save_detection(folder,detection):
    e.write(folder/'detected_surfaces.json',serializable_detection(detection))
    e.write(folder/'sampled_palette.json',reflow.chart_palette(detection['palette']))
    for name in ('light_mask','dark_mask','boundary_mask'):
        Image.fromarray(detection[name].astype('uint8')*255).save(folder/(name+'.png'))


def fit_attempt(source,policy,blueprint,artwork_path,folder,*,reduced=False):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    artwork=Image.open(artwork_path).convert('RGB')
    if artwork.size!=(source.width,source.height):raise ValueError('Artwork must match the declared native canvas.')
    source_hash=e.sha(Path(artwork_path).read_bytes())
    detection=detect_surfaces(source,artwork,blueprint,policy);_save_detection(folder,detection)
    report,plan=reflow.fit_surfaces(source,policy,artwork,blueprint,detection)
    e.write(folder/'fit_report.json',report)
    if plan is None:return dict(passed=False,reason='no_feasible_surface_fit',fit_report=report),None
    e.write(folder/'fit_plan.json',plan)
    validation=reflow.validate(source,plan,policy,artwork,detection)
    validation.update(artwork_source_sha256=source_hash,artwork_unchanged=e.sha(Path(artwork_path).read_bytes())==source_hash,
                      minimum_font_reduction_used=reduced)
    if not validation['artwork_unchanged']:
        validation['issues'].append('The observed artwork file changed during fitting.')
        validation.update(passed=False,status='failed')
    e.write(folder/'validation_report.json',validation)
    if not validation['passed']:return validation,None
    page=reflow.compose(source,plan,artwork);(folder/'final_infographic.svg').write_bytes(e.raw(page))
    reflow.raster_composite(source,plan,artwork).save(folder/'cpu_composite.png')
    from native_browser import render_and_validate
    browser=render_and_validate(folder/'final_infographic.svg',folder/'final_infographic.png',source,plan)
    e.write(folder/'browser_validation.json',browser)
    validation['browser']=browser;validation['passed']=validation['passed'] and browser['passed']
    validation['status']='passed' if validation['passed'] else 'failed';e.write(folder/'validation_report.json',validation)
    return validation,plan if validation['passed'] else None


def run_job(source_path,registry,output,*,policy_path=HERE/'standard_policy.json',scaffold=None,
            allow_paid=False,artwork=None,screen_only=False):
    output=Path(output).resolve();started=time.monotonic()
    source,policy,blueprint=prepare_job(source_path,registry,output,policy_path,scaffold)
    if blueprint is None:return e.read(output/'pipeline_status.json')
    final_status=output/'pipeline_status.json'
    saved=e.read(final_status) if final_status.exists() else {}
    if saved.get('status')=='validated_draft' or (output/'final').exists():
        cached=verify_final_receipt(output,source,policy)
        if cached['passed']:
            return cached['status']
        status=dict(status='final_cache_invalid',final_exported=False,paid_work_started=False,
            cached_output_preserved=True,cache_validation=cached,source_content_dropped=False,
            **_content_scope(output))
        e.write(output/'final_cache_failure.json',status);e.write(final_status,status);return status
    if screen_only or not allow_paid and artwork is None:
        status=dict(status='capacity_ready',paid_work_started=False,canonical_records=sum(len(c.chart['records']) for c in source.components if c.chart),
            next_step='Run the same command with --allow-paid for grounded art direction and GPT Image 2 artwork.',
            **_content_scope(output))
        e.write(final_status,status);return status
    art_folder=output/'art_direction';generation=output/'artwork';last=None
    history=output/'resilience_history.json'
    attempts=e.read(history) if history.exists() else []
    if not isinstance(attempts,list):raise ValueError('Preserve resilience history as an append-only list.')
    if artwork is None:
        art_folder.mkdir(exist_ok=True)
        shutil.copy2(output/'blueprint/layout_blueprint.png',art_folder/'layout_blueprint.png')
        prepare_direction(art_folder,source,blueprint,allow_paid=allow_paid)
        context=build_context(source,blueprint,output/'blueprint/layout_blueprint.png');spec=e.read(art_folder/'art_direction.json')
    else:
        context=None;spec=None
        e.write(output/'artwork_replay.json',dict(source=str(Path(artwork).resolve()),new_image_calls=0,
            replay_is_not_new_end_to_end_model_validation=True))
    for number in (1,2):
        if artwork is not None:
            if number>1:break
            art_path=Path(artwork).resolve()
        else:
            prompt=art_folder/'art_prompt.txt'
            if number==2:
                prompt=art_folder/'art_prompt_retry.txt'
                if not prompt.exists():
                    prompt.write_text(compile_prompt(spec,context,fit_failure=last),encoding='utf-8')
            receipt=generate_page(generation,output/'blueprint/layout_blueprint.png',prompt,
                (source.width,source.height),allow_paid=allow_paid,attempt=number)
            art_path=Path(receipt['artwork_path'])
        from report import ocr
        artwork_check=ocr(art_path);folder=choose_fit_folder(output,number)
        folder.mkdir(exist_ok=True);e.write(folder/'artwork_ocr.json',artwork_check)
        if artwork_check['status']!='passed':
            last=dict(passed=False,reason='artwork_contains_possible_text',artwork_ocr=artwork_check);plan=None
        else:last,plan=fit_attempt(source,policy,blueprint,art_path,folder)
        attempts.append(dict(image_attempt=number,fit_passed=plan is not None,report=str(folder),minimum_font_reduction=False,
            cpu_fit_revision=folder.name))
        e.write(output/'resilience_history.json',attempts)
        if plan is not None:
            selected=folder;break
        if number==2:
            if artwork_check['status']=='passed':
                relaxed=reflow.relaxed_policy(policy);relaxed_folder=folder/'font_reduction_10pct'
                last,plan=fit_attempt(source,relaxed,blueprint,art_path,relaxed_folder,reduced=True)
                attempts.append(dict(image_attempt=number,fit_passed=plan is not None,report=str(relaxed_folder),minimum_font_reduction=True,
                    cpu_fit_revision=folder.name))
                e.write(output/'resilience_history.json',attempts)
                if plan is not None:selected=relaxed_folder;break
    if plan is None:
        status=dict(status='no_valid_surface_reflow',last_failure=last,artwork_unchanged=True,
            full_page_image_jobs=0 if artwork is not None else len(e.read(generation/'image_calls.json')),
            maximum_regeneration_retries=1,minimum_font_reduction_limit=.10,source_content_dropped=False,final_exported=False)
        status.update(_content_scope(output))
        e.write(final_status,status);return status
    for name in FINAL_FILES[:-1]:
        if not (selected/name).is_file():raise ValueError('Passing fit is missing a required export: '+name)
    final=output/'final';final.mkdir(exist_ok=True)
    for name in ('final_infographic.svg','final_infographic.png','fit_plan.json','validation_report.json','browser_validation.json'):
        if (selected/name).exists():shutil.copy2(selected/name,final/name)
    shutil.copy2(art_path,final/'artwork.png')
    status=dict(status='validated_draft',architecture='blueprint_full_page_surface_reflow',selected_fit=str(selected),
        canonical_record_count=sum(len(c.chart['records']) for c in source.components if c.chart),
        source_sha256=source.digest,registry_sha256=source.registry_hash,source_unchanged=True,
        full_page_image_jobs=0 if artwork is not None else len(e.read(generation/'image_calls.json')),
        maximum_regeneration_retries=1,minimum_font_reduction_used=selected.name=='font_reduction_10pct',
        minimum_font_reduction_limit=.10,artwork_modified_by_fitter=False,white_cover_up_boxes_added=False,
        native_chart_types=[c.chart['kind'] for c in source.components if c.chart],
        human_aesthetic_review_required=True,elapsed_seconds=round(time.monotonic()-started,2),production_platform_modified=False,
        **_content_scope(output))
    status['final_receipt']='final_receipt.json'
    write_final_receipt(output,source,policy,status)
    e.write(final_status,status)
    (output/'index.html').write_text('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Illustrated surface reflow</title><main style="max-width:1300px;margin:24px auto;padding:16px;font:16px/1.5 system-ui"><h1>Illustrated surface reflow</h1><p>Native content passed technical checks. Editorial quality requires visual review.</p><p><a href="pipeline_status.json">Status</a> · <a href="final/validation_report.json">Validation</a> · <a href="final/final_infographic.svg">Native SVG</a></p><img style="width:100%;height:auto" src="final/final_infographic.png" alt="Native infographic composed on a full illustrated page"></main></html>',encoding='utf-8')
    return status


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True);parser.add_argument('--registry',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--scaffold',type=Path)
    parser.add_argument('--policy',type=Path,default=HERE/'standard_policy.json')
    parser.add_argument('--allow-paid',action='store_true');parser.add_argument('--capacity-only',action='store_true')
    parser.add_argument('--artwork',type=Path)
    args=parser.parse_args(argv)
    try:
        status=run_job(args.source,args.registry,args.output,policy_path=args.policy,scaffold=args.scaffold,
            allow_paid=args.allow_paid,artwork=args.artwork,screen_only=args.capacity_only)
        print(json.dumps(status,indent=2));return 0 if status['status'] in ('capacity_ready','validated_draft') else 2
    except Exception as error:
        args.output.mkdir(parents=True,exist_ok=True)
        from art_direction import _safe_error
        status=dict(status='execution_error',exception_type=type(error).__name__,error=_safe_error(error),final_exported=False)
        e.write(args.output/'execution_error.json',status);e.write(args.output/'pipeline_status.json',status)
        print(json.dumps(status,indent=2));return 2


if __name__=='__main__':raise SystemExit(main())
