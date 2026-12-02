"""Original artistic workflow driven by a measured, variable-length contract.

Image calls use the unmodified official imagegen CLI, never another SDK client.
"""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

from PIL import Image, ImageDraw, ImageFilter
import numpy as np
from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel, ConfigDict

import engine as e

WORKSPACE=Path(__file__).resolve().parents[3]
REFERENCE=WORKSPACE/'engine/experiments/template_fit_pilot'
CLI=WORKSPACE/'tools/image_gen.py'
MODEL='gpt-5.4-2026-03-05'


def source_at(folder,registry):
    contract=e.read(folder/'source_contract.json')
    source=e.load_source(contract['source'],registry,contract.get('scaffold'))
    if source.digest!=contract['source_sha256'] or source.registry_hash!=contract['registry_sha256']:
        raise ValueError('The source or canonical registry changed.')
    if source.scaffold_hash!=contract.get('scaffold_sha256'): raise ValueError('The selected scaffold changed.')
    return source


def brief(folder,registry):
    if (folder/'art_request.json').exists(): raise ValueError('A brief was already attempted; preserve its audit.')
    source=source_at(folder,registry); plan=e.read(folder/'preflight_plan.json')
    if e.read(folder/'preflight_validation.json')['status']!='passed': raise ValueError('No valid measured blueprint.')
    sys.path.insert(0,str(REFERENCE))
    from auto_written_prompt import AutoStory, SYSTEM, validate_story, compile_prompt
    phrases=[dict(id=p['id'],text=p['text'],role=c.role) for c in source.components for p in c.paragraphs]
    coverage=sum(r['box'][2]*r['box'][3] for r in plan)/(source.width*source.height)
    limit=2 if coverage>.5 else 3 if coverage>.35 else 4
    regions=[dict(id=c.id,role=c.role,normalized_box=[round(v/d,4) for v,d in zip(r['box'],[source.width,source.height,source.width,source.height])],
        word_count=sum(len(p['text'].split()) for p in c.paragraphs),chart_type=c.chart['kind'] if c.chart else None,
        record_count=len(c.chart['records']) if c.chart else 0) for c,r in zip(source.components,plan)]
    context=dict(verified_source_phrases=phrases,measured_feasible_role_arrangement=regions,
        content_area_fraction=coverage,maximum_illustration_subjects=limit,
        instruction='The blueprint is already measured with ALL labels and complete paragraphs. Design around this content budget, not around a smaller imaginary chart. Use fewer contextual subjects for a dense layout. No need to fill every gap with an object.')
    system=SYSTEM+'\nRespect maximum_illustration_subjects. Base the approximate layout summary on the measured arrangement, not the original unfitted occupied pixels. Preserve chart/type and role order. Never suggest shrinking or omitting informative content to enlarge the illustration.'
    e.write(folder/'art_request.json',dict(model=MODEL,system=system,input=context))
    load_dotenv(WORKSPACE/'.env',override=False)
    response=OpenAI(timeout=180,max_retries=0).responses.parse(model=MODEL,instructions=system,
        input=json.dumps(context,ensure_ascii=False),text_format=AutoStory,max_output_tokens=5000,
        reasoning={'effort':'low'})
    if response.output_parsed is None: raise ValueError('No complete grounded art brief.')
    story=response.output_parsed.model_dump(); grounding=validate_story(story,phrases)
    e.write(folder/'art_story.json',story); e.write(folder/'art_grounding.json',grounding)
    if not grounding['passed'] or len(story['subjects'])>limit: raise ValueError('Art brief failed grounding/content-budget validation.')
    prompt=compile_prompt(story,dict(canvas=dict(width=source.width,height=source.height)))
    roles={c.role for c in source.components}
    if 'kpi' not in roles:
        prompt=prompt.replace('The statistic surface can be a rich dark teal material with generous space for light native text. ','')
        prompt+='\nThis input has NO KPI/statistic component. Do not invent a statistic plaque or reserve an extra statistic surface.\n'
    if 'chart' not in roles:
        prompt=prompt.replace('The chart area must be a usable calm light region for a complete native vector chart that our code will draw later. ','')
        prompt+='\nThis input has NO chart. Do not reserve an extra chart surface.\n'
    if any(c.role=='media' and not c.paragraphs for c in source.components):
        prompt+='\nExisting informative illustration slots in the blueprint will be inserted exactly after painting. Integrate the surrounding scene with their actual colors and edges. Do not paint another copy of those subjects behind or beneath the occupied slot. Do not add an extra illustration frame.\n'
    prompt+='\nThe measured blueprint contains the complete native chart and text at their final readable proportions. Its occupied reading areas are real content budgets, not placeholders to shrink. Keep every complete plot field light and low-detail, including the full axes/legend extent. Develop illustrations around, not through, these measured reading areas.\n'
    (folder/'art_prompt.txt').write_text(prompt,encoding='utf-8')
    e.write(folder/'art_receipt.json',dict(model=response.model,response_id=response.id,
        source_sha256=source.digest,blueprint_sha256=e.sha((folder/'layout_blueprint.png').read_bytes()),
        subject_limit=limit,source_quote_validation=grounding['passed'],quality_scaffold='original_artistic_scaffold_with_present_role_constraints'))
    print('Grounded brief ready; original artistic scaffold retained.',flush=True)


def image_size(width,height):
    """Respect source orientation within image-model resolution constraints."""
    if min(width,height)<=0: raise ValueError('Invalid image dimensions.')
    ratio=min(3.,max(1/3,width/height))
    width=math.sqrt(1_327_104*ratio); height=width/ratio
    w=max(16,round(width/16)*16); h=max(16,round(height/16)*16)
    if w>3*h: w=3*h
    if h>3*w: h=3*w
    return f'{w}x{h}'


def image_call(folder,stage,prompt,inputs,output,mask=None):
    ledger=folder/'image_calls.json'
    calls=e.read(ledger) if ledger.exists() else []
    if any(c['stage']==stage for c in calls): raise ValueError('This image operation was already attempted; no automatic duplicate call.')
    if len(calls)>=2: raise ValueError('Experiment budget: one artwork and one local repair.')
    width,height=Image.open(inputs[0]).size
    command=[sys.executable,str(CLI),'edit','--model','gpt-image-2','--size',image_size(width,height),
        '--quality','high','--output-format','png','--no-augment','--prompt-file',str(prompt),'--out',str(output)]
    for path in inputs: command+=['--image',str(path)]
    if mask: command+=['--mask',str(mask)]
    row=dict(stage=stage,model='gpt-image-2',status='started',command=command,
        input_sha256={Path(p).name:e.sha(Path(p).read_bytes()) for p in inputs},
        prompt_sha256=e.sha(Path(prompt).read_bytes()),mask_sha256=e.sha(Path(mask).read_bytes()) if mask else None)
    calls.append(row); e.write(ledger,calls)
    load_dotenv(WORKSPACE/'.env',override=False)
    start=time.monotonic()
    with (folder/f'{stage}.log').open('w',encoding='utf-8') as log:
        result=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,timeout=240)
    row.update(status='completed' if result.returncode==0 and output.exists() else 'failed',
        elapsed_seconds=round(time.monotonic()-start,2),returncode=result.returncode)
    if output.exists(): row['output_sha256']=e.sha(output.read_bytes())
    e.write(ledger,calls)
    if row['status']!='completed': raise RuntimeError('Image operation failed; see its saved log.')


def artwork(folder,registry):
    source=source_at(folder,registry)
    image_call(folder,'full_artwork',folder/'art_prompt.txt',[folder/'layout_blueprint.png'],folder/'model_artwork.png')
    Image.open(folder/'model_artwork.png').convert('RGB').resize((source.width,source.height),Image.Resampling.LANCZOS).save(folder/'artwork.png')
    print('Integrated illustrated page generated.',flush=True)


def cleanup(folder,registry,art_path,component_id):
    source=source_at(folder,registry); rows=e.read(folder/'preflight_plan.json')
    if any(c.id==component_id and c.role=='media' and not c.paragraphs for c in source.components):
        raise ValueError('A reading-field repair must not target the hidden background beneath a fixed image asset.')
    matches=[r for r in rows if r['component_id']==component_id]
    if len(matches)!=1: raise ValueError('Unknown failed component ID.')
    x,y,w,h=map(round,matches[0]['box']); original=Image.open(art_path).convert('RGB')
    if original.size!=(source.width,source.height): raise ValueError('Artwork canvas mismatch.')
    margin=28
    box=(max(0,x-margin),max(0,y-margin),min(source.width,x+w+margin),min(source.height,y+h+margin))
    crop=original.crop(box); crop.save(folder/'repair_input.png')
    allowed=Image.new('L',crop.size,0)
    ImageDraw.Draw(allowed).rectangle((x-box[0],y-box[1],x+w-box[0]-1,y+h-box[1]-1),fill=255)
    mask=Image.new('RGBA',crop.size,'white'); mask.putalpha(Image.eval(allowed,lambda v:255-v)); mask.save(folder/'repair_mask.png')
    prompt='''This is a LOCAL CROP of an existing illustrated infographic, not a request for a new scene. Clear the entire transparent masked reading field. Remove all people, buildings, vehicles, plants and dark strokes inside it. Continue the same quiet light paper and subtle painted wash already visible around its edges, with natural material continuity. Preserve the surrounding opaque context band and existing outer painted framing. No new panel, card, border, whitening halo, blur, text, digits, charts, symbols or objects. The complete native chart/text is inserted afterward. Do not preserve a foreground subject inside the reading field. Return the same crop and framing, only repaired.'''
    (folder/'repair_prompt.txt').write_text(prompt,encoding='utf-8')
    image_call(folder,'local_reading_surface_repair',folder/'repair_prompt.txt',[folder/'repair_input.png'],folder/'repair_model.png',folder/'repair_mask.png')
    generated=Image.open(folder/'repair_model.png').convert('RGB').resize(crop.size,Image.Resampling.LANCZOS)
    feather=np.minimum(np.asarray(allowed),np.asarray(allowed.filter(ImageFilter.GaussianBlur(5))))
    repaired=Image.composite(generated,crop,Image.fromarray(feather))
    final=original.copy(); final.paste(repaired,box[:2]); final.save(folder/'artwork_repaired.png')
    global_mask=Image.new('L',original.size,0); global_mask.paste(allowed,box[:2]); outside=np.asarray(global_mask)==0
    changes=int(np.count_nonzero(np.any(np.asarray(final)[outside]!=np.asarray(original)[outside],axis=1)))
    if changes: raise ValueError('A localized repair changed outside pixels.')
    e.write(folder/'repair_audit.json',dict(component_id=component_id,field=matches[0]['box'],crop=list(box),
        source_artwork_sha256=e.sha(Path(art_path).read_bytes()),outside_edit_field_pixel_changes=changes,
        flat_material_layer_used=False,field_geometry_authority='measured_preflight_plan'))
    print('Local painted-surface repair complete; outside pixels unchanged.',flush=True)


def reblend(folder,art_path):
    """Match the edited crop to its unchanged painted context, without inference."""
    audit=e.read(folder/'repair_audit.json'); box=tuple(audit['crop'])
    original=Image.open(art_path).convert('RGB'); crop=original.crop(box)
    generated=Image.open(folder/'repair_model.png').convert('RGB').resize(crop.size,Image.Resampling.LANCZOS)
    allowed=Image.eval(Image.open(folder/'repair_mask.png').getchannel('A'),lambda v:255-v)
    before=np.asarray(crop,dtype=float); after=np.asarray(generated,dtype=float)
    from scipy.ndimage import uniform_filter
    old_luma=e.light(before); new_luma=e.light(after)
    old_texture=np.sqrt(np.maximum(0,uniform_filter(old_luma**2,9)-uniform_filter(old_luma,9)**2))
    samples=(np.asarray(allowed)==0)&(old_luma>.55)&(new_luma>.55)&(old_texture<.03)
    offset=np.median(before[samples]-after[samples],axis=0) if samples.sum()>=100 else np.zeros(3)
    adjusted=Image.fromarray(np.clip(after+offset,0,255).astype('uint8'))
    feather=np.minimum(np.asarray(allowed),np.asarray(allowed.filter(ImageFilter.GaussianBlur(18))))
    result=Image.composite(adjusted,crop,Image.fromarray(feather))
    final=original.copy(); final.paste(result,box[:2])
    outside=Image.new('L',original.size,0); outside.paste(allowed,box[:2]); unchanged=np.asarray(outside)==0
    changes=int(np.count_nonzero(np.any(np.asarray(final)[unchanged]!=np.asarray(original)[unchanged],axis=1)))
    if changes: raise ValueError('Reblending changed outside pixels.')
    final.save(folder/'artwork_repaired_blended.png')
    e.write(folder/'repair_blend_audit.json',dict(context_pixels=int(samples.sum()),rgb_offset=offset.tolist(),
        method='median_color_offset_from_unchanged_quiet_crop_border_plus_feather_inside_edit_field',
        outside_edit_field_pixel_changes=changes,new_model_calls=0,flat_material_layer_used=False))
    print('Repair color matched to original quiet border; no model call.',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage',choices=('brief','artwork','cleanup','reblend'))
    p.add_argument('--experiment',type=Path,required=True)
    p.add_argument('--registry',type=Path)
    p.add_argument('--artwork',type=Path)
    p.add_argument('--component')
    args=p.parse_args(); folder=args.experiment.resolve()
    if args.stage=='brief': brief(folder,args.registry)
    elif args.stage=='artwork': artwork(folder,args.registry)
    elif args.stage=='reblend':
        if not args.artwork: raise ValueError('--artwork is required.')
        reblend(folder,args.artwork)
    else:
        if not args.artwork or not args.component: raise ValueError('Cleanup requires --artwork and --component.')
        cleanup(folder,args.registry,args.artwork,args.component)
