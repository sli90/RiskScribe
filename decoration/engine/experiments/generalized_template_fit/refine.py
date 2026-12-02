"""Dynamic typography B and component B; A artwork and chart stay frozen."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image
from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

import engine as e
from workflow import source_at, WORKSPACE, MODEL


class TypeRow(BaseModel):
    model_config=ConfigDict(extra='forbid')
    component_id:str
    display_font:Literal['Georgia','Segoe UI','Palatino Linotype','Trebuchet MS']
    body_font:Literal['Georgia','Segoe UI','Palatino Linotype','Trebuchet MS']
    scale:float=Field(ge=.8,le=1.2)
    ink:str


class Typography(BaseModel):
    model_config=ConfigDict(extra='forbid')
    styles:list[TypeRow]


class Emphasis(BaseModel):
    model_config=ConfigDict(extra='forbid')
    paragraph_id:str
    phrase:str


class DesignRow(BaseModel):
    model_config=ConfigDict(extra='forbid')
    component_id:str
    accent:str
    motif:Literal['none','short_rule','swoosh']
    emphasis:list[Emphasis]


class Design(BaseModel):
    model_config=ConfigDict(extra='forbid')
    styles:list[DesignRow]


def call(output,system,data,schema,image):
    import base64
    e.write(output/'request.json',dict(model=MODEL,system=system,input=data,image_sha256=e.sha(image.read_bytes())))
    load_dotenv(WORKSPACE/'.env',override=False)
    response=OpenAI(timeout=180,max_retries=0).responses.parse(model=MODEL,instructions=system,
        input=[dict(role='user',content=[dict(type='input_text',text=json.dumps(data,ensure_ascii=False)),
            dict(type='input_image',image_url='data:image/png;base64,'+base64.b64encode(image.read_bytes()).decode())])],
        text_format=schema,max_output_tokens=6000)
    if response.output_parsed is None: raise ValueError('No complete design proposal.')
    value=response.output_parsed.model_dump()
    e.write(output/'proposal.json',value)
    e.write(output/'receipt.json',dict(model=response.model,response_id=response.id,status='completed'))
    return value


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=('typography','components'))
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--registry',type=Path)
    parser.add_argument('--reuse-proposal',type=Path)
    args=parser.parse_args(); baseline=args.baseline.resolve(); output=args.output.resolve()
    source=source_at(baseline,args.registry); policy=e.read(baseline/'policy.json')
    if e.read(baseline/'validation_report.json')['status']!='passed': raise ValueError('The baseline has not passed validation.')
    output.mkdir(parents=True,exist_ok=False)
    for name in ('source_contract.json','policy.json'):
        (output/name).write_bytes((baseline/name).read_bytes())
    art=Image.open(baseline/'artwork.png').convert('RGB'); art.save(output/'artwork.png')
    plan=e.read(baseline/'fit_plan.json')
    prose=[c for c in source.components if c.role not in {'chart','media'}]
    inputs=[dict(id=c.id,role=c.role,paragraphs=c.paragraphs,actual_box=r['box'],measured_size=r['size'])
            for c,r in zip(source.components,plan) if c in prose]
    styles=e.read(baseline/'styles.json') if (baseline/'styles.json').exists() else {}
    if args.stage=='typography':
        system='''Inspect this actual illustrated infographic and propose coherent editorial typography for EVERY supplied component ID. The source words and data are read-only. Choose a deliberate display/body font pair using only the supplied schema's installed families. Favor human editorial character and readable hierarchy, not dashboard uniformity. Font scale is bounded and code retains its minimum legibility policy. Supply a readable opaque #RRGGBB ink per component, respecting actual light/dark painted surfaces. Do not return positions, new wording, chart styles, backgrounds, or factual claims. Change the display/body treatment meaningfully from Georgia/Segoe UI if suitable. The complete A chart and painting are frozen. Return each input ID exactly once.'''
        if args.reuse_proposal: raise ValueError('Proposal reuse is currently supported for component-only CPU refinement.')
        proposal=call(output,system,dict(components=inputs,policy=policy),Typography,baseline/'final_infographic.png')
    else:
        reduced=art.resize((128,128)).quantize(colors=14); palette=reduced.getpalette()
        colors=['#%02x%02x%02x'%tuple(palette[i*3:i*3+3]) for _,i in sorted(reduced.getcolors(),reverse=True)]
        system='''Inspect the actual illustrated infographic. Refine native editorial components without changing the painting, chart, current fonts, or any wording/data. Return every supplied component ID exactly once. Select accent colors from the supplied painting-sampled palette, using exact hex values. Use a sparse set of short rules or gentle underline swooshes where useful, not one generic decoration on every component. Source/footer normally needs no ornament. Choose short exact source phrases for bold emphasis, at most six words per phrase. Each emphasis must use its own paragraph_id, with verbatim spelling and punctuation; do not rewrite text or select an entire long paragraph. Return no coordinates, arbitrary SVG, panels, icons, new text or images. Code reserves space and checks readability and collisions.'''
        if args.reuse_proposal:
            saved=args.reuse_proposal.resolve()
            request=e.read(saved.parent/'request.json')
            if request['image_sha256']!=e.sha((baseline/'final_infographic.png').read_bytes()): raise ValueError('Saved design belongs to a different baseline.')
            proposal=Design.model_validate(e.read(saved)).model_dump()
            e.write(output/'proposal.json',proposal)
            e.write(output/'request.json',{**request,'reused_from':str(saved.parent/'request.json')})
            e.write(output/'receipt.json',dict(status='reused',previous_proposal=str(saved),new_model_calls=0))
        else:
            proposal=call(output,system,dict(components=inputs,palette=colors),Design,baseline/'final_infographic.png')
    rows=proposal['styles']
    if len(rows)!=len(prose) or {r['component_id'] for r in rows}!={c.id for c in prose}: raise ValueError('Missing or duplicate component design IDs.')
    repairs=[]
    entities=list(dict.fromkeys(label for c in source.components if c.chart for label in c.chart.get('labels',[]) if len(label)>3))
    for row in rows:
        identity=row['component_id']; style=styles.setdefault(identity,{})
        if args.stage=='typography':
            if not re.fullmatch(r'#[a-fA-F0-9]{6}',row['ink']): raise ValueError('Invalid ink.')
        else:
            if row['accent'] not in colors: raise ValueError('Accent not sampled from painting.')
            phrases={p['id']:p['text'] for c in prose if c.id==identity for p in c.paragraphs}
            for emphasis in row['emphasis']:
                text=phrases.get(emphasis['paragraph_id'],''); phrase=emphasis['phrase']
                if not 1<=len(phrase.split())<=6 or not re.search(r'(?<!\w)'+re.escape(phrase)+r'(?!\w)',text):
                    raise ValueError('Emphasis is not an exact source phrase.')
                start=text.find(phrase); end=start+len(phrase)
                for entity in entities:
                    for match in re.finditer(re.escape(entity),text):
                        if max(start,match.start())<min(end,match.end()):
                            start=min(start,match.start()); end=max(end,match.end())
                expanded=text[start:end]
                if expanded!=phrase:
                    repairs.append(dict(paragraph_id=emphasis['paragraph_id'],before=phrase,after=expanded,
                        reason='retain_complete_original_data_label_in_emphasis',words_changed=False))
                    emphasis['phrase']=expanded
        style.update(row)
    e.write(output/'emphasis_repairs.json',repairs)
    e.write(output/'styles.json',styles)
    fixed={r['component_id']:r for c,r in zip(source.components,plan) if c.role in {'chart','media'}}
    audit,chosen=e.art_fit(source,policy,art,plan,styles,fixed)
    e.write(output/'fit_report.json',audit)
    if chosen is None:
        print(dict(status='no_feasible_refinement',stage=args.stage),flush=True); return 2
    root=e.compose(source,chosen,policy,art)
    before=ET.fromstring((baseline/'final_infographic.svg').read_bytes())
    chart_before=[e.raw(n) for n in before.iter() if n.get('data-chart')]
    chart_after=[e.raw(n) for n in root.iter() if n.get('data-chart')]
    image_before=e.raw(next(n for n in before if e.tag(n)=='image'))
    image_after=e.raw(next(n for n in root if e.tag(n)=='image'))
    report=e.audit(source,chosen,root,policy,art)
    report.update(frozen_chart_unchanged=chart_before==chart_after,frozen_painting_unchanged=image_before==image_after)
    if chart_before!=chart_after or image_before!=image_after: report['status']='failed'
    e.write(output/'validation_report.json',report); e.write(output/'fit_plan.json',chosen)
    if report['status']!='passed':
        e.raster(root,source.width,source.height).save(output/'rejected_candidate.png')
        print(dict(status='failed_validation',stage=args.stage),flush=True); return 2
    (output/'final_infographic.svg').write_bytes(e.raw(root))
    e.raster(root,source.width,source.height).save(output/'final_infographic.png')
    print(dict(status='passed',stage=args.stage,records=report['record_count'],chart_frozen=True,painting_frozen=True),flush=True)
    return 0


if __name__=='__main__': raise SystemExit(main())
