"""Append-only operational timing shared by controller and CPU subprocesses.

Example (no model code is called by this module)::

    timing.configure(output, redactor=providers.safe_error)
    child_env.update(timing.child_environment())
    with timing.span('benchmark', kind='batch_wall'):
        token = timing.workflow_submitted('gpt', 'case_01')
        # At worker entry:
        with timing.context(profile='gpt', case='case_01'):
            timing.workflow_started(token)
            with timing.resource_slot(CPU_LOCK, 'fit') as measured:
                result = run_cpu_stage()
                measured.annotate(cache_reused=False)
        # Include independent audit, reporting and packaging before ending wall.

API spans measure client roundtrip; a stock image CLI span includes its process
startup and output handling. Neither is a claim of server-only model compute.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable
import uuid

ROOT_ENV='RISKSCRIBE_TIMING_ROOT'
RUN_ENV='RISKSCRIBE_TIMING_RUN_ID'
_CONFIG=None
_METADATA=ContextVar('riskscribe_timing_metadata',default=None)
_PARENT=ContextVar('riskscribe_timing_parent',default=None)


def _utc():return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class TimingContext:
    root: Path
    run_id: str
    redactor: Callable[[Any],str] | None=None


def configure(root,run_id=None,redactor=None):
    """Initialize one process; inherited environment preserves the batch ID."""
    global _CONFIG
    root=Path(root).resolve()
    inherited=os.getenv(RUN_ENV) if os.getenv(ROOT_ENV) and Path(os.environ[ROOT_ENV]).resolve()==root else None
    identity=str(run_id or inherited or (_utc().replace(':','')+'_'+uuid.uuid4().hex[:12]))
    (root/'timing/events').mkdir(parents=True,exist_ok=True)
    _CONFIG=TimingContext(root,identity,redactor)
    return _CONFIG


def _configuration():
    if _CONFIG is not None:return _CONFIG
    if os.getenv(ROOT_ENV):return configure(os.environ[ROOT_ENV],os.getenv(RUN_ENV))
    return None


def child_environment():
    """Merge into an explicitly constructed child env; does not mutate os.environ."""
    config=_configuration()
    return {ROOT_ENV:str(config.root),RUN_ENV:config.run_id} if config else {}


@contextmanager
def context(**metadata):
    """Thread/task-local case identity; nested values are restored on exit."""
    merged=dict(_METADATA.get() or {});merged.update(metadata)
    token=_METADATA.set(merged)
    try:yield merged
    finally:_METADATA.reset(token)


def _safe_string(value,config):
    text=str(value)
    if config.redactor:
        try:return config.redactor(text)
        except Exception:return '[redaction failed; value omitted]'
    for name,secret in os.environ.items():
        if secret and len(secret)>5 and (any(x in name.upper() for x in ['KEY','TOKEN','SECRET','PASSWORD']) or name in {'CLAUDE_API','GEMINI_IMAGE'}):
            text=text.replace(secret,'[REDACTED]')
    return re.sub(r'(?:sk[-_]|AIza)[A-Za-z0-9_-]{10,}','[REDACTED]',text)[:4000]


def _clean(value,config,key=''):
    if isinstance(value,Path):value=str(value)
    if isinstance(value,str):
        if key.lower() in {'api_key','credential','credential_value','secret','password','access_token','authorization'}:return '[REDACTED]'
        return _safe_string(value,config)
    if isinstance(value,dict):return {str(k):_clean(v,config,str(k)) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [_clean(v,config) for v in value]
    if value is None or isinstance(value,(bool,int,float)):return value
    return _safe_string(value,config)


def _emit(config,record):
    identity=uuid.uuid4().hex
    value={'schema':'riskscribe.operational_timing.event.v1','run_id':config.run_id,'event_id':identity,
        'utc':_utc(),'monotonic_ns':time.perf_counter_ns(),'pid':os.getpid(),'thread_id':threading.get_ident(),**record}
    folder=config.root/'timing/events';folder.mkdir(parents=True,exist_ok=True)
    temporary=folder/('.'+identity+'.writing');target=folder/(str(value['monotonic_ns'])+'_'+identity+'.json')
    try:
        with temporary.open('x',encoding='utf-8') as stream:
            json.dump(_clean(value,config),stream,ensure_ascii=False,sort_keys=True,allow_nan=False)
            stream.write('\n');stream.flush();os.fsync(stream.fileno())
        # A hard link publishes a complete file atomically without replacing a
        # previous event. Both paths are inside the owned timing directory.
        os.link(temporary,target)
    finally:temporary.unlink(missing_ok=True)
    return value


def event(kind,stage=None,**metadata):
    config=_configuration()
    if config is None:return None
    merged=dict(_METADATA.get() or {});merged.update(metadata)
    category=merged.pop('category',kind);duration=merged.pop('duration_seconds',None)
    value={'kind':kind,'stage':stage or kind,'category':category,'metadata':merged}
    if duration is not None:value['duration_seconds']=duration
    return _emit(config,value)


class Span:
    def __init__(self,stage,kind='stage',**metadata):
        self.stage=stage;self.category=kind;self.metadata=dict(_METADATA.get() or {})
        self.metadata.update(metadata);self.metadata.setdefault('cache_reused',False)
        self.config=_configuration();self.span_id=uuid.uuid4().hex;self.parent_id=_PARENT.get()
        self.started_ns=None;self._token=None;self._status=None

    def annotate(self,**metadata):
        if 'status' in metadata:self._status=metadata.pop('status')
        self.metadata.update(metadata)
        return self

    def __enter__(self):
        self.entered_ns=time.perf_counter_ns();self._token=_PARENT.set(self.span_id)
        if self.config:_emit(self.config,{'kind':'span_start','span_id':self.span_id,'parent_span_id':self.parent_id,
            'stage':self.stage,'category':self.category,'metadata':self.metadata,'entered_monotonic_ns':self.entered_ns})
        # Do not charge event-file publication to API/CPU service or lock wait.
        # The outer batch wall still includes nested instrumentation overhead.
        self.started_ns=time.perf_counter_ns()
        return self

    def __exit__(self,exc_type,exc,traceback):
        finished=time.perf_counter_ns()
        status='error' if exc_type else self._status or ('cached' if self.metadata.get('cache_reused') else 'completed')
        extra={'error_type':exc_type.__name__,'error_message':str(exc)} if exc_type else {}
        try:
            if self.config:_emit(self.config,{'kind':'span_end','span_id':self.span_id,'parent_span_id':self.parent_id,
                'stage':self.stage,'category':self.category,'metadata':self.metadata,'status':status,
                'entered_monotonic_ns':self.entered_ns,'started_monotonic_ns':self.started_ns,'finished_monotonic_ns':finished,
                'start_event_publication_seconds':(self.started_ns-self.entered_ns)/1e9,
                'duration_seconds':(finished-self.started_ns)/1e9,**extra})
        finally:
            if self._token is not None:_PARENT.reset(self._token)
        return False


def span(stage,kind='stage',**metadata):return Span(stage,kind,**metadata)


@contextmanager
def resource_slot(lock,stage,*,execution_kind='cpu_execution',**metadata):
    """Split lock queue time from active work; always release an acquired slot."""
    with span(stage,kind='cpu_queue',**metadata):lock.acquire()
    try:
        with span(stage,kind=execution_kind,**metadata) as execution:yield execution
    finally:lock.release()


def workflow_submitted(profile,case,**metadata):
    identity=uuid.uuid4().hex
    token={'workflow_id':identity,'profile':profile,'case':case}
    record=event('workflow_submitted','workflow',category='workflow_queue',**token,**metadata)
    if record:token['run_id']=record['run_id']
    token['submitted_monotonic_ns']=time.perf_counter_ns()
    return token


def workflow_started(token,**metadata):
    started=time.perf_counter_ns()
    bindings=dict(token);bindings.update(metadata)
    return event('workflow_started','workflow',category='workflow_queue',
        duration_seconds=max(0,(started-token['submitted_monotonic_ns'])/1e9),**bindings)
