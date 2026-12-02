"""Offline timing summaries. Never equates overlapping service sums with wall time."""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime,timezone
import json
import math
import os
from pathlib import Path
from statistics import mean,median
import uuid


def _percentile(values,fraction):
    values=sorted(values)
    if not values:return None
    position=(len(values)-1)*fraction;lo=int(position);hi=min(lo+1,len(values)-1)
    return values[lo]+(values[hi]-values[lo])*(position-lo)


def _stats(rows):
    durations=[r['duration_seconds'] for r in rows]
    return {'count':len(rows),'sum_seconds':sum(durations),'mean_seconds':mean(durations) if durations else None,
        'median_seconds':median(durations) if durations else None,'p90_seconds':_percentile(durations,.9),
        'min_seconds':min(durations) if durations else None,'max_seconds':max(durations) if durations else None,
        'errors':sum(r.get('status')=='error' for r in rows),
        'cached':sum(r.get('metadata',{}).get('cache_reused') is True for r in rows)}


def _group(rows,keys):
    grouped=defaultdict(list)
    for row in rows:
        values=[]
        for key in keys:
            meta=row.get('metadata',{})
            value=meta.get(key,row.get(key))
            if key=='profile':value=meta.get('profile',meta.get('profile_id',value))
            if key=='case':value=meta.get('case',meta.get('case_id',value))
            if key=='model':value=meta.get('requested_model',meta.get('model',value))
            values.append(str(value) if value is not None else 'unrecorded')
        grouped[tuple(values)].append(row)
    return [{**dict(zip(keys,identity)),**_stats(values)} for identity,values in sorted(grouped.items())]


def _atomic_json(path,data):
    temporary=path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.writing')
    try:
        temporary.write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')
        os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)


def build(root,*,run_id=None,write=True):
    root=Path(root).resolve();folder=root/'timing/events';events=[];invalid=[]
    for path in sorted(folder.glob('*.json')):
        try:
            row=json.loads(path.read_text(encoding='utf-8'),parse_constant=lambda value:(_ for _ in ()).throw(ValueError('Nonfinite event JSON')))
            if row.get('schema')!='riskscribe.operational_timing.event.v1':raise ValueError('Unexpected event schema.')
            if run_id is None or row.get('run_id')==run_id:events.append(row)
        except (OSError,ValueError,TypeError) as exc:invalid.append({'path':str(path),'error_type':type(exc).__name__})
    runs=[];all_records=[]
    for identity in sorted({str(e['run_id']) for e in events}):
        chosen=[e for e in events if str(e['run_id'])==identity]
        starts={};ends={};duplicates=[]
        for event in chosen:
            if event.get('kind') not in {'span_start','span_end'}:continue
            target=starts if event['kind']=='span_start' else ends;key=event.get('span_id')
            if key in target:duplicates.append({'span_id':key,'kind':event['kind']})
            else:target[key]=event
        unfinished=[{'span_id':key,'stage':r.get('stage'),'category':r.get('category'),'metadata':r.get('metadata',{}),
            'started_at_utc':r.get('utc')} for key,r in starts.items() if key not in ends]
        orphaned=[key for key in ends if key not in starts]
        records=[]
        for end in ends.values():
            duration=end.get('duration_seconds')
            if not isinstance(duration,(int,float)) or not math.isfinite(duration) or duration<0:
                invalid.append({'event_id':end.get('event_id'),'error_type':'InvalidDuration'});continue
            records.append(dict(end,record_type='span'))
        for point in chosen:
            if point.get('kind')=='workflow_started' and isinstance(point.get('duration_seconds'),(int,float)) and math.isfinite(point['duration_seconds']) and point['duration_seconds']>=0:
                records.append(dict(point,record_type='workflow_queue',status='completed'))
        walls=[r for r in records if r.get('category')=='batch_wall' and r.get('status')!='error']
        wall=max(walls,key=lambda r:r['duration_seconds']) if walls else None
        runs.append({'run_id':identity,'event_count':len(chosen),'completed_span_records':len(ends),
            'batch_wall_seconds':wall['duration_seconds'] if wall else None,
            'batch_wall_stage':wall.get('stage') if wall else None,
            'batch_wall_complete':wall is not None and not any(r.get('category')=='batch_wall' for r in unfinished),
            'batch_wall_span_count':len(walls),'timing_complete':not unfinished and not orphaned and not duplicates,
            'unfinished_spans':unfinished,'orphaned_span_end_ids':orphaned,'duplicate_span_events':duplicates,
            'by_category':_group(records,['category']),'by_stage':_group(records,['category','stage']),
            'by_profile':_group(records,['profile','category']),
            'by_case':_group(records,['profile','case','category']),
            'by_model':_group([r for r in records if r.get('category') in {'api_roundtrip','cli_roundtrip'}],['model','category']),
            'status_counts':dict(Counter(r.get('status','unrecorded') for r in records)),
            'cached_span_count':sum(r.get('metadata',{}).get('cache_reused') is True for r in records),
            'cache_reuse_point_count':sum(r.get('kind')=='cache_reuse' for r in chosen)})
        all_records.extend(records)
    report={'schema':'riskscribe.operational_timing.summary.v1','generated_at_utc':datetime.now(timezone.utc).isoformat(),
        'root':str(root),'event_count':len(events),'run_count':len(runs),'runs':runs,
        'invalid_event_files':invalid,'unpublished_event_files':len(list(folder.glob('*.writing'))),
        'timing_complete':bool(runs) and all(r['timing_complete'] for r in runs) and not invalid and not list(folder.glob('*.writing')),
        'operational_timing_only':True,'pure_server_model_compute_measured':False,
        'notes':['Batch wall comes only from the explicit completed batch_wall span, through its declared endpoint.',
            'API roundtrip includes client/network overhead; stock image CLI timing also includes process and file overhead.',
            'SVG validation/rendering and CPU execution are separate from API/CLI spans.',
            'Workflow and CPU queues are separate. Stage totals can overlap or nest and must not be summed as batch wall.',
            'Active span durations exclude their own start-event publication; outer batch wall includes nested instrumentation overhead.',
            'Missing span ends remain unfinished; no timeout, cached result, or missing event is assumed to be a successful execution.'],
        'reporter_model_calls':0}
    if write:
        root.mkdir(parents=True,exist_ok=True);_atomic_json(root/'TIMING_SUMMARY.json',report)
        csv_path=root/'TIMING_EVENTS.csv';temporary=csv_path.with_name('.'+csv_path.name+'.'+uuid.uuid4().hex+'.writing')
        fields=['run_id','profile','case','stage','category','status','duration_seconds','cache_reused','pid','span_id']
        try:
            with temporary.open('w',encoding='utf-8',newline='') as stream:
                writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
                for row in all_records:
                    meta=row.get('metadata',{})
                    writer.writerow({**{k:row.get(k) for k in fields},'profile':meta.get('profile',meta.get('profile_id')),
                        'case':meta.get('case',meta.get('case_id')),'cache_reused':meta.get('cache_reused',False)})
            os.replace(temporary,csv_path)
        finally:temporary.unlink(missing_ok=True)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',required=True)
    parser.add_argument('--run-id');parser.add_argument('--no-write',action='store_true');args=parser.parse_args()
    result=build(args.output,run_id=args.run_id,write=not args.no_write)
    print(json.dumps({'event_count':result['event_count'],'run_count':result['run_count'],
        'invalid_events':len(result['invalid_event_files']),'batch_walls':[{k:r[k] for k in ['run_id','batch_wall_seconds','batch_wall_complete']} for r in result['runs']]}))
