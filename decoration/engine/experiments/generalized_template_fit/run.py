"""Standalone generic fitting experiment. CPU commands never call a remote API."""
import argparse
from pathlib import Path
import shutil

from PIL import Image
import engine as e

HERE=Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase',choices=('preflight','fit'))
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--registry',type=Path)
    parser.add_argument('--scaffold',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--artwork',type=Path)
    parser.add_argument('--policy',type=Path,default=HERE/'policy.json')
    args=parser.parse_args()
    output=args.output.resolve()
    output.mkdir(parents=True,exist_ok=False)
    policy=e.read(args.policy)
    source=e.load_source(args.source,args.registry,args.scaffold)
    e.write(output/'source_contract.json',dict(source=str(source.path),source_sha256=source.digest,
        registry=str(args.registry.resolve()) if args.registry else None,registry_sha256=source.registry_hash,
        scaffold=str(args.scaffold.resolve()) if args.scaffold else None,scaffold_sha256=source.scaffold_hash,
        geometry_authority='Step 5 normalized scaffold regions' if args.scaffold else 'renderer-owned source SVG occupied bounds; not raw LayoutBank equality',
        canvas=[source.width,source.height],
        components=[dict(id=c.id,role=c.role,original_box=c.box,allowed_envelope=e.envelope(c,source,policy),
            paragraphs=c.paragraphs,chart={k:v for k,v in c.chart.items() if k not in {'records'}} if c.chart else None)
            for c in source.components]))
    e.write(output/'policy.json',policy)
    audit,plan=e.preflight(source,policy)
    e.write(output/'capacity_report.json',audit)
    if plan is None:
        print({k:v for k,v in audit.items() if k!='candidate_geometry'})
        return 2
    e.write(output/'preflight_plan.json',plan)
    guide=e.compose(source,plan,policy)
    e.raster(guide,source.width,source.height).save(output/'layout_blueprint.png')
    (output/'layout_blueprint.svg').write_bytes(e.raw(guide))
    checks=e.audit(source,plan,guide,policy)
    e.write(output/'preflight_validation.json',checks)
    if checks['status']!='passed':
        raise ValueError('Measured blueprint failed its independent content audit.')
    if args.phase=='preflight':
        print({'status':'feasible','canvas':[source.width,source.height],'components':len(plan),'records':checks['record_count']})
        return 0
    if args.artwork is None: raise ValueError('--artwork is required for fit.')
    art=Image.open(args.artwork).convert('RGB').resize((source.width,source.height),Image.Resampling.LANCZOS)
    art.save(output/'artwork.png')
    audit,plan=e.art_fit(source,policy,art,plan)
    e.write(output/'fit_report.json',audit)
    if plan is None:
        print({k:v for k,v in audit.items() if k!='candidate_geometry'})
        return 2
    e.write(output/'fit_plan.json',plan)
    root=e.compose(source,plan,policy,art)
    checks=e.audit(source,plan,root,policy,art)
    e.write(output/'validation_report.json',checks)
    if checks['status']!='passed': raise ValueError('Composition failed content validation.')
    (output/'final_infographic.svg').write_bytes(e.raw(root))
    e.raster(root,source.width,source.height).save(output/'final_infographic.png')
    print(checks)
    return 0


if __name__=='__main__':
    raise SystemExit(main())
