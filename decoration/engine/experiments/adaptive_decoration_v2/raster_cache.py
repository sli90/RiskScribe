"""Optional process-local memoization of exact, self-contained native rasters.

The original renderer is called on every cache miss. Keys contain the exact
serialized SVG bytes and output dimensions; no SVG canonicalization, geometry,
palette, mask, or fitting rule changes. Every returned image is independent of
the private retained image. External resources and live font text bypass the
cache because their render state is not fully described by SVG bytes.

Use one context in each worker, around a case or native-fit invocation::

    with exact_raster_cache(native.e, max_bytes=128 * 1024**2) as cache:
        result = native.fit_artwork(...)
    receipt['raster_cache'] = cache.stats()

The budget bounds retained SVG bytes plus uncompressed image payload, rather
than promising an exact Python process RSS limit. Entry count separately caps
object/metadata overhead. The process-global engine adapter must not be changed
by another context owner while this context is active. No integration is
performed by importing this module.
"""
from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
import functools
import re
import threading

from PIL import Image


_RASTER_DATA_URI = re.compile(r'^data:image/(?:png|jpeg|webp);',re.I)
_CSS_URL = re.compile(r'url\(\s*([\"\']?)(.*?)\1\s*\)',re.I|re.S)
_LIVE_TAGS = {'text','tspan','textPath','foreignObject','script','animate','animateMotion','animateTransform','set'}


def _local_reference(value):
    value=value.strip()
    return value.startswith('#') or bool(_RASTER_DATA_URI.match(value))


def _self_contained(node):
    """Conservatively exclude hidden file/network/font dependencies.

    Native source validation remains the caller's authority. This extra cache
    eligibility check does not reject inputs: ineligible SVGs render normally.
    """
    for child in node.iter():
        if not isinstance(child.tag,str):continue
        if child.tag.rsplit('}',1)[-1] in _LIVE_TAGS:return False
        values=list(child.attrib.values())
        if child.tag.rsplit('}',1)[-1]=='style':values.append(child.text or '')
        for key,value in child.attrib.items():
            if key=='{http://www.w3.org/XML/1998/namespace}base' and value:return False
            if key.rsplit('}',1)[-1]=='href' and not _local_reference(value):return False
        for value in values:
            if re.search(r'@(?:import|font-face)\b',value,re.I):return False
            if re.search(r'url\s*\(',value,re.I):
                references=list(_CSS_URL.finditer(value))
                # An unrecognized CSS expression bypasses rather than guesses.
                if not references or any(not _local_reference(match[2]) for match in references):return False
                if len(references)!=len(re.findall(r'url\s*\(',value,re.I)):return False
    return True


def _copy(image):
    result=image.copy()
    result.info=deepcopy(image.info)
    return result


class ExactRasterCache:
    """A bounded exact-input LRU, installed only for the context duration."""
    def __init__(self,engine,*,max_bytes=128*1024**2,max_entries=128,enabled=True):
        for name,value in [('max_bytes',max_bytes),('max_entries',max_entries)]:
            if isinstance(value,bool) or not isinstance(value,int) or value<=0:
                raise ValueError(name+' must be a positive integer.')
        if not isinstance(enabled,bool):raise ValueError('enabled must be a boolean.')
        if not callable(getattr(engine,'raster',None)) or not callable(getattr(engine,'raw',None)):
            raise TypeError('The engine must expose callable raster and raw helpers.')
        self.engine=engine;self.max_bytes=max_bytes;self.max_entries=max_entries;self.enabled=enabled
        self._entries=OrderedDict();self._bytes=0;self._active=False;self._lock=threading.RLock()
        self._counts={key:0 for key in ['requests','eligible_requests','hits','misses','bypasses','render_calls','render_errors','oversized_results','evictions','peak_retained_payload_bytes']}

    def __enter__(self):
        if self._active:raise RuntimeError('The same raster-cache context cannot be entered twice.')
        self._original=self.engine.raster
        @functools.wraps(self._original)
        def cached(n,w,h):return self._raster(n,w,h)
        self._installed=cached;self._active=True;self._patched=self.enabled
        if self._patched:self.engine.raster=cached
        return self

    def __exit__(self,exc_type,exc_value,traceback):
        changed=self._patched and self.engine.raster is not self._installed
        if self._patched and not changed:self.engine.raster=self._original
        self._active=False
        self.clear()
        if changed and exc_type is None:
            raise RuntimeError('engine.raster changed while the raster-cache context owned it; the newer adapter was preserved.')
        return False

    def clear(self):
        with self._lock:
            self._entries.clear();self._bytes=0

    def stats(self):
        with self._lock:
            return dict(schema='riskscribe.exact_native_raster_cache.v1',enabled=self.enabled,
                **self._counts,retained_entries=len(self._entries),retained_payload_bytes=self._bytes,
                max_payload_bytes=self.max_bytes,max_entries=self.max_entries,
                exact_svg_bytes_and_dimensions_only=True,render_math_changed=False,
                copies_returned=True,ineligible_inputs_rendered_without_cache=True)

    def _render(self,n,w,h):
        self._counts['render_calls']+=1
        try:return self._original(n,w,h)
        except BaseException:
            self._counts['render_errors']+=1
            raise

    def _raster(self,n,w,h):
        with self._lock:
            if not self._active:return self._original(n,w,h)
            self._counts['requests']+=1
            # Retain the original engine's dimension and error semantics. The
            # type is part of the key so int/float/custom values never alias.
            try:
                key=(self.engine.raw(n),type(w),w,type(h),h)
                hash(key)
            except (TypeError,ValueError):
                self._counts['bypasses']+=1
                return self._render(n,w,h)
            if not _self_contained(n):
                self._counts['bypasses']+=1
                return self._render(n,w,h)
            self._counts['eligible_requests']+=1
            if key in self._entries:
                image,cost=self._entries.pop(key);self._entries[key]=(image,cost)
                self._counts['hits']+=1
                return _copy(image)
            self._counts['misses']+=1
            image=self._render(n,w,h)
            if not isinstance(image,Image.Image):return image
            cost=len(key[0])+len(image.tobytes())
            if cost>self.max_bytes:
                self._counts['oversized_results']+=1
                return image
            while self._entries and (len(self._entries)>=self.max_entries or self._bytes+cost>self.max_bytes):
                _,(_,old_cost)=self._entries.popitem(last=False)
                self._bytes-=old_cost;self._counts['evictions']+=1
            self._entries[key]=(_copy(image),cost);self._bytes+=cost
            self._counts['peak_retained_payload_bytes']=max(self._counts['peak_retained_payload_bytes'],self._bytes)
            return image


def exact_raster_cache(engine,**options):
    """Create an optional cache context without modifying an engine yet."""
    return ExactRasterCache(engine,**options)
