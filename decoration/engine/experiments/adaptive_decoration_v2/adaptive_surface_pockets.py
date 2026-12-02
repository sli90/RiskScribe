"""Reserve observed reading capacity in every distinct quiet material pocket.

This supplements the existing detector without editing artwork, thresholds,
source anchors, or repository modules. Complete grid cells remain mandatory.
"""
from copy import deepcopy

import numpy as np
from scipy.ndimage import label, find_objects

import adaptive_surface_detection as surfaces


def supplement_pocket_candidates(detection, policy):
    config=surfaces._options(policy)
    stride=config['grid_pixels']
    height,width=detection['light_mask'].shape
    summary={}
    for identity,record in detection['components'].items():
        sx,sy,sw,sh=map(int,record['search_box'])
        ax,ay,aw,ah=record['anchor_box']
        before=len(record['candidates']);pockets=[]
        polarities=['light','dark'] if record['role'] in {'kpi','ACCENT_BANNER'} else ['light']
        existing={(row['polarity'],tuple(row['box'])) for row in record['candidates']}
        for polarity in polarities:
            ink=detection['palette']['light_text_hex' if polarity=='dark' else 'ink_hex']
            if not ink:continue
            mask=detection[polarity+'_mask'][sy:sy+sh,sx:sx+sw]
            gh,gw=sh//stride,sw//stride
            if not gh or not gw:continue
            grid=mask[:gh*stride,:gw*stride].reshape(gh,stride,gw,stride).all((1,3))
            labels,count=label(grid)
            areas=np.bincount(labels.ravel())
            for label_id,region in enumerate(find_objects(labels),1):
                if region is None or areas[label_id]*stride*stride<config['minimum_area']:continue
                ys,xs=region
                pw,ph=(xs.stop-xs.start)*stride,(ys.stop-ys.start)*stride
                if pw<config['minimum_width'] or ph<config['minimum_height']:continue
                local=np.repeat(np.repeat(labels[region]==label_id,stride,axis=0),stride,axis=1)
                ox,oy=sx+xs.start*stride,sy+ys.start*stride
                local_anchor=[ax-ox,ay-oy,aw,ah]
                options=surfaces._rectangles(local,[0,0,pw,ph],local_anchor,config)
                if not options:continue
                ordered=sorted(options,key=lambda b:(-b[2]*b[3],-b[2],-b[3],b))
                retained=[]
                for candidate in (
                    ordered[0],
                    min(options,key=lambda b:(-b[2],-b[2]*b[3],b)),
                    min(options,key=lambda b:(-b[3],-b[2]*b[3],b)),
                    *ordered[:4],
                ):
                    if candidate not in retained:retained.append(candidate)
                additions=[]
                for bx,by,bw,bh in retained:
                    box=[ox+bx,oy+by,bw,bh]
                    key=(polarity,tuple(box))
                    if key in existing:continue
                    crop=detection[polarity+'_mask'][box[1]:box[1]+bh,box[0]:box[0]+bw]
                    if crop.shape!=(bh,bw) or not crop.all():
                        raise ValueError('A reserved pocket rectangle is not fully inscribed in the observed quiet mask.')
                    overlap=max(0,min(box[0]+bw,ax+aw)-max(box[0],ax))*max(0,min(box[1]+bh,ay+ah)-max(box[1],ay))
                    motion=((box[0]+bw/2-ax-aw/2)/width)**2+((box[1]+bh/2-ay-ah/2)/height)**2
                    row=dict(box=box,polarity=polarity,ink_hex=ink,score=float(motion*2-overlap/max(1.,aw*ah)*.2-bw*bh/(width*height)*.1),
                        anchor_covered_fraction=float(overlap/max(1.,aw*ah)),inscribed_in_usable_mask=True,
                        native_glyph_fit_verified=False,spatial_pocket_reserved=True,
                        observed_grid_component=int(label_id),observed_grid_component_pixels=int(areas[label_id]*stride*stride),
                        ink_authority='Global observed pigment seed only; actual native glyph and bar contrast must pass before placement.')
                    record['candidates'].append(row);existing.add(key);additions.append(box)
                pockets.append(dict(polarity=polarity,grid_component=int(label_id),
                    area_pixels=int(areas[label_id]*stride*stride),reserved_boxes=additions))
        record['spatial_pocket_candidates_added']=len(record['candidates'])-before
        record['spatial_pocket_reservation']=pockets
        record['status']='detected' if record['candidates'] else 'no_usable_surface'
        detection['audit']['components'][identity]=deepcopy(record)
        summary[identity]=dict(original_candidates=before,final_candidates=len(record['candidates']),
            distinct_quiet_grid_pockets=len(pockets),added_candidates=record['spatial_pocket_candidates_added'])
    detection['audit']['spatial_pocket_supplement']=dict(
        method='Connected components of complete observed quiet grid cells; reserve area/width/height capacity per pocket before global fitting.',
        artwork_modified=False,thresholds_modified=False,source_anchors_modified=False,
        all_new_rectangles_fully_inscribed=True,global_score_pruning_not_reapplied=True,
        no_case_specific_coordinates=True,components=summary)
    missing=[key for key,row in detection['components'].items() if not row['candidates']]
    detection['audit']['components_without_surfaces']=missing
    detection['audit']['components_with_candidates']=len(detection['components'])-len(missing)
    detection['audit']['status']='surfaces_missing' if missing else 'observed'
    return detection
