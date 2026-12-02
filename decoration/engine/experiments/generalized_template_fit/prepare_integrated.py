"""Create a fact-identical measured guide, removing only unoccupied row bands."""
import argparse
from copy import deepcopy
import math
from pathlib import Path
import shutil

import engine as e

HERE=Path(__file__).resolve().parent


def compact(plan,height,gap=60,margin=32):
    bands=[]
    for row in sorted(plan,key=lambda r:r['box'][1]):
        y=row['box'][1]; end=y+row['box'][3]
        if bands and y<=bands[-1][1]: bands[-1][1]=max(bands[-1][1],end)
        else: bands.append([y,end])
    removed=[]; previous=0
    for start,end in bands:
        keep=margin if previous==0 else gap
        if start-previous>keep: removed.append([previous+keep,start])
        previous=end
    def shift(y): return y-sum(max(0,min(y,b)-a) for a,b in removed)
    chosen=deepcopy(plan)
    for row in chosen: row['box'][1]=shift(row['box'][1])
    final=min(height,math.ceil(max(r['box'][1]+r['box'][3] for r in chosen)+margin))
    return chosen,final,removed


def prepare(source_path,registry_path,output):
    output.mkdir(parents=True,exist_ok=False)
    source=e.load_source(source_path,registry_path)
    p=e.read(HERE/'policy.json'); p['canonical_chart_reflow']=True
    p['chart_aspect_ratios']=[1.35,1.65,1.95,1.15]
    factor=max(.9,min(1.4,source.width/1000))
    p['font_preferred']={key:round(value*factor,1) for key,value in p['font_preferred'].items()}
    p['chart_text_scale']=factor
    p['font_minimums']['chart']=max(p['font_minimums']['chart'],math.ceil(10*factor))
    e.write(output/'policy.json',p)
    for name in ('immutable_registry.json','render_manifest.json','llm_decoration_plan.json'):
        origin=registry_path if name=='immutable_registry.json' else source_path.with_name(name)
        if origin.exists(): shutil.copy2(origin,output/name)
    shutil.copy2(source_path,output/'original.svg')
    e.raster(e.SafeET.fromstring(source_path.read_bytes()),source.width,source.height).save(output/'original.png')
    audit,plan=e.preflight(source,p); e.write(output/'capacity_before_compaction.json',audit)
    if plan is None: raise ValueError('No measured composition; do not request artwork.')
    initial=e.compose(source,plan,p)
    integrity=e.audit(source,plan,initial,p); e.write(output/'guide_integrity.json',integrity)
    if integrity['status']!='passed': raise ValueError('Guide changed locked content or encoding.')
    chosen,height,removed=compact(plan,source.height,gap=max(40,min(72,p['font_preferred']['body']*3)))
    for i in range(len(chosen)):
        for j in range(i+1,len(chosen)):
            if not e.valid_pair(source.components[i],chosen[i]['box'],source.components[j],chosen[j]['box'],p['component_gap']-.1):
                raise ValueError('Compaction changed relative layout order or caused overlap.')
    root=e.compose(source,chosen,p)
    root.set('height',str(height));root.set('viewBox',f'0 0 {source.width} {height}')
    root.set('data-original-source-sha256',source.digest)
    owner=next(n for n in root if n.get('id')=='native-verified-content')
    owner.set('id','renderer-owned-content')
    media_ids={c.id for c in source.components if c.role=='media'}
    for component in owner:
        component.set('data-binding-id',component.get('data-component'))
        if component.get('data-component') in media_ids:
            # A selected illustration is renderer-owned content in a derived
            # guide, even if the original generator labeled its wrapper mutable.
            for node in component.iter():
                if node.get('data-authority')=='mutable-decoration':node.set('data-authority','renderer-owned-media')
    (output/'source.svg').write_bytes(e.raw(root))
    roundtrip=e.load_source(output/'source.svg',output/'immutable_registry.json')
    if [(c.id,c.role) for c in source.components]!=[(c.id,c.role) for c in roundtrip.components]:
        raise ValueError('Derived guide lost or reclassified a source component on reload.')
    original_images=[e.raw(n) for c in source.components if c.role=='media' for n in c.native.iter() if e.tag(n)=='image']
    loaded_images=[e.raw(n) for c in roundtrip.components if c.role=='media' for n in c.native.iter() if e.tag(n)=='image']
    if original_images!=loaded_images:raise ValueError('Derived guide changed a selected image payload.')
    e.write(output/'roundtrip_audit.json',dict(passed=True,all_component_ids_and_roles_preserved=True,
        selected_image_payloads_unchanged=True,selected_image_count=len(original_images)))
    e.raster(root,source.width,height).save(output/'composition_guide.png')
    e.write(output/'composition_transform.json',dict(original_source=str(source.path),original_source_sha256=source.digest,
        canonical_registry_sha256=source.registry_hash,original_canvas=[source.width,source.height],
        output_canvas=[source.width,height],removed_empty_bands=removed,block_order_preserved=True,
        blocks=[dict(id=c.id,original_box=c.box,measured_box=a['box'],compacted_box=b['box'])
            for c,a,b in zip(source.components,plan,chosen)],
        data_changed=False,chart_subtypes_changed=False,chart_geometry_rebuilt=True,
        per_template_rules=False,plain_fallback_enabled=False))
    print(dict(status='measured_guide_ready',canvas=[source.width,height],records=integrity['canonical_record_count']),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',required=True,type=Path);p.add_argument('--registry',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    a=p.parse_args();prepare(a.source.resolve(),a.registry.resolve(),a.output.resolve())
