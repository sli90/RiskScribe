"""Isolated CPU stages for the Section 6 comparison. No model clients called."""
from __future__ import annotations
import argparse
from copy import deepcopy
from pathlib import Path
import shutil
import sys
sys.dont_write_bytecode=True
from runtime import modules,historical_policy

def result_copy(row,outdir):
    return modules()['route']._copy_native_pass(row,Path(outdir)/'final')

def fit(cache,artwork,outdir):
    m=modules();route=m['route'];f=route._frozen_modules();native=f['native']
    folder=Path(outdir);folder.mkdir(parents=True,exist_ok=True)
    policy=historical_policy()
    # Same source, policy and original pigment synchronization as the successful
    # reference, with the original independent exported contrast requirements.
    sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'automatic_decoration'))
    import validation
    from raster_cache import exact_raster_cache
    selected=None;proof=None;sync=[]
    with exact_raster_cache(native.e):
        fitted=native.fit_artwork(artwork['path'],cache['prepared_dir'],folder/'fit',.15,
            policy=policy,allow_relaxation=True)
        if fitted.get('passed'):
            for index,target in enumerate((6.,9.,15.),1):
                dest=folder/f'contrast_{index:02d}'
                receipt=validation.synchronize_ink(cache['source_svg'],folder/'fit',dest,
                    artwork['path'],target_ratio=target)
                sync.append(receipt)
                if receipt.get('status')!='passed' and not receipt.get('passed'):continue
                proof=validation.validate_fit(dest,cache['source_svg'],artwork['path'])
                if proof.get('passed'):selected=str(dest);break
    row=dict(attempt=artwork['attempt'],relaxation=.15,artwork_path=artwork['path'],
        artwork_sha256=artwork['sha256'],source_svg_sha256=cache['source_svg_sha256'],
        fit_dir=str(folder/'fit'),native_fit=fitted,independent_validation=proof,
        validated_candidate_folder=selected,diagnostic_reused=False,
        unresolved_components=fitted.get('unresolved_components',[r['component_id'] for r in fitted.get('failures',[])]),
        palette_sync_receipts=sync,api_calls=0)
    ocr=route._ocr(cache,artwork)
    unresolved=list(dict.fromkeys(row['unresolved_components'] or []))
    boxes=m['p'].read(Path(cache['prepared_dir'])/'structural_layout.json')['boxes']
    if not unresolved and not (proof and proof.get('passed')):unresolved=list(boxes)
    manifest=m['p'].read(Path(cache['prepared_dir'])/'canonical_manifest.json');canvas=manifest['canvas']
    return dict(artwork=artwork,row=row,ocr=ocr,ocr_clean=ocr.get('status')=='passed' and not ocr.get('detections'),
        unresolved=unresolved,unresolved_component_count=len(unresolved),
        target_pixel_union_area=m['router'].union_area([boxes[k] for k in unresolved],canvas['width'],canvas['height']),
        independent_validation=proof)

def action(name,payload,outdir):
    m=modules();p=m['p'];route=m['route'];native=m['native'];folder=Path(outdir);folder.mkdir(parents=True,exist_ok=True)
    cache=deepcopy(payload['cache'])
    if name=='prepare':
        path=folder/'informative_blueprint.png'
        native.render_original(cache,path)
        frozen=route._frozen_modules()['native']
        source,plan=frozen.load_source(cache['prepared_dir'])
        context=m['earlier'].build_context(source,plan,path)
        return dict(blueprint=str(path),blueprint_sha256=p.sha(path),context=context,
            native_canvas=[source.width,source.height],route=m['router'].inspect_prepared(cache['prepared_dir'],cache['case_id']))
    if name=='fit':return fit(cache,payload['artwork'],folder)
    if name=='plan_a':
        selected=payload['selected']
        if selected['unresolved_component_count']==0:
            return dict(status='native_pass',final=result_copy(selected,folder))
        if selected['unresolved_component_count']>=3:return dict(status='escalate_to_B',reason='three_or_more_raw_unresolved')
        rescue=route._rescue_plan(cache,selected,folder)
        if rescue.get('status')!='planned' or len(rescue.get('unresolved',[]))>=3:
            return dict(status='escalate_to_B',reason='joint_plan_needs_three_or_more_or_is_infeasible',rescue=rescue)
        preparation=route._prepare(cache,selected,rescue,folder)
        return dict(status='seam_prepared',rescue=rescue,preparation=preparation)
    if name=='finish_a':
        selected=payload['selected'];prepared=payload['prepared'];edited=payload['edited']
        combined=route._compose_seam(selected,prepared['preparation'],edited,folder)
        if not combined.get('identity_proof',{}).get('passed'):raise ValueError('Seam pixel ownership failed.')
        painting=combined['output_path']
        rescue=prepared['rescue']
        f=route._frozen_modules();policy=historical_policy()
        policy['stage2_surface_overrides']={r['component_id']:r['box'] for r in rescue['unresolved']}
        # Enriched fit uses the same source guard and overridden reading surfaces;
        # the eventual passive compositor is the documented fallback.
        with f['base'].exact_raster_cache(f['native'].e):
            fitted=f['enrichment'].fit_artwork(painting,cache['prepared_dir'],folder/'rescued_fit',.15,
                policy=policy,allow_relaxation=True)
        if fitted.get('passed'):
            sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'automatic_decoration'))
            import validation
            for index,target in enumerate((6.,9.,15.),1):
                target_dir=folder/f'rescued_contrast_{index:02d}'
                ink=validation.synchronize_ink(cache['source_svg'],folder/'rescued_fit',target_dir,painting,target_ratio=target)
                if ink.get('status')!='passed' and not ink.get('passed'):continue
                proof=validation.validate_fit(target_dir,cache['source_svg'],painting)
                if proof.get('passed'):
                    row=dict(selected,row=dict(selected['row'],validated_candidate_folder=str(target_dir)),
                        artwork=dict(selected['artwork'],path=painting,sha256=p.sha(painting)),independent_validation=proof)
                    return dict(final=result_copy(row,folder),seam_composition=combined)
        plan=route.inplace_plan(cache)
        final=native.compose(cache,plan,painting,folder/'passive',p.read(cache['art_direction_path']))
        return dict(final=final,seam_composition=combined,warning='local_cpu_fallback_after_one_seam_no_regeneration')
    if name=='prepare_b':
        plan=m['layout'].plan_spread(cache,folder/'layout')
        context=m['spread'].context_for(cache,plan)
        # Preflight verifies native geometry only; no prior artistic theme is
        # required for a newly uploaded canonical packet.
        direction=p.read(cache['art_direction_path'])
        foreground=native.prepare_foreground(cache,plan,direction,folder/'native_preflight')
        return dict(plan=plan,context=context,preflight=foreground['diagnostics'])
    if name in {'compose_b','fallback_a'}:
        plan=payload.get('plan') or route.inplace_plan(cache)
        direction=payload.get('direction') or p.read(cache['art_direction_path'])
        try:final=native.compose(cache,plan,payload['artwork_path'],folder/'native',direction)
        except Exception as exc:final=native.emergency_export(cache,plan,folder/'emergency',direction,error=str(exc))
        return dict(final=final)
    raise ValueError('Unknown CPU action.')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('action');parser.add_argument('--payload',required=True)
    parser.add_argument('--outdir',required=True);args=parser.parse_args()
    m=modules();m['p'].frozen_check()
    outdir=Path(args.outdir).resolve()
    result=action(args.action,m['p'].read(args.payload),outdir)
    m['p'].write(outdir/'result.json',result)

if __name__=='__main__':main()
