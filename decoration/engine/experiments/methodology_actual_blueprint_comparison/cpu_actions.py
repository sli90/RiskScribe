"""Actual native infographic guides plus unchanged Section 6 CPU stages."""
from __future__ import annotations
import argparse
import importlib.util
from pathlib import Path
import sys
sys.dont_write_bytecode=True
from runtime import modules,BASE_METHOD

spec=importlib.util.spec_from_file_location('_actual_guide_base_cpu',BASE_METHOD/'cpu_actions.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)

def action(name,payload,outdir):
    result=base.action(name,payload,outdir)
    if name!='prepare_b':return result
    m=modules();p=m['p'];folder=Path(outdir);plan=result['plan']
    # The planned foreground contains the real original words, glyphs, native
    # charts and labels at the exact translated scale-one positions.
    source=folder/'native_preflight/expanded_reference.svg'
    raw=folder/'actual_infographic_blueprint_rgba.png'
    actual=folder/'actual_infographic_blueprint.png'
    receipt=p.render_svg(source,raw,[plan['width'],plan['height']],transparent=True)
    from PIL import Image
    direction=p.read(payload['cache']['art_direction_path'])
    paper=direction.get('palette',{}).get('paper_hex','#F2F7F4')
    with Image.open(raw) as ink:
        ground=Image.new('RGBA',ink.size,paper);ground.alpha_composite(ink.convert('RGBA'))
        ground.convert('RGB').save(actual)
    previous=plan['blueprint']
    plan['reservation_blueprint']=previous
    plan['blueprint']=dict(path=str(actual.resolve()),sha256=p.sha(actual),
        width=plan['width'],height=plan['height'],contains_native_text=True,contains_native_charts=True,
        kind='actual_rendered_expanded_informative_SVG',structural_reservations_retained_in_plan=True)
    result.update(plan=plan,actual_blueprint=dict(path=str(actual.resolve()),sha256=p.sha(actual),
        foreground_svg=str(source.resolve()),foreground_svg_sha256=p.sha(source),
        geometry_preservation=result['preflight']['canonical'],renderer=receipt,
        contains_actual_native_content=True,api_calls=0))
    return result

def main():
    parser=argparse.ArgumentParser();parser.add_argument('action');parser.add_argument('--payload',required=True)
    parser.add_argument('--outdir',required=True);args=parser.parse_args()
    m=modules();m['p'].frozen_check();folder=Path(args.outdir).resolve()
    result=action(args.action,m['p'].read(args.payload),folder)
    m['p'].write(folder/'result.json',result)

if __name__=='__main__':main()
