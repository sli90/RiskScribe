"""Process-local CPU recovery for frozen-chart baseline paint preservation.

Same CLI as cpu.py. Only two styling predicates differ: a frozen native chart's
line strokes remain unchanged during fitting and Stage-2 enrichment. All native
geometry/paint assertions, wrapping, scale trials, contrast and browser checks
are retained. No provider clients or API calls are introduced.
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import ast
from copy import deepcopy
import hashlib
import importlib.util
import inspect
import json
from pathlib import Path
from types import SimpleNamespace
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
ADAPTER = Path(__file__).resolve()
BASE_PATH = HERE / "cpu.py"
EXPECTED_BASE_SHA256 = "e31fe276f73ff6bb427349e6fc70ccab4ae1ae2dbe29f7965966949d98f72029"


def digest(value):
    return hashlib.sha256(value.encode("utf-8") if isinstance(value,str) else value).hexdigest()


def file_sha(path):
    return digest(Path(path).read_bytes())


if file_sha(BASE_PATH) != EXPECTED_BASE_SHA256:
    raise ValueError("The frozen base CPU revision changed; review this adapter before execution.")
_spec = importlib.util.spec_from_file_location("_full_pipeline_frozen_line_base_cpu", BASE_PATH)
base = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = base
_spec.loader.exec_module(base)

FITTER_OLD = "if component.chart and component.chart.get('native_reflow_kind')=='horizontal-bar' and e.tag(node)=='line' and node.get('stroke'):node.set('stroke',ink)"
FITTER_NEW = "if component.chart and component.chart.get('native_reflow_kind')=='horizontal-bar' and not reflow_audit.get('frozen_native_chart') and e.tag(node)=='line' and node.get('stroke'):node.set('stroke',ink)"
ENRICH_OLD = 'if component.chart and component.chart.get("native_reflow_kind") == "horizontal-bar" and native.e.tag(node) == "line" and node.get("stroke"):'
ENRICH_NEW = 'if component.chart and component.chart.get("native_reflow_kind") == "horizontal-bar" and not row["native_reflow"].get("frozen_native_chart") and native.e.tag(node) == "line" and node.get("stroke"):'
FROZEN_ASSERTION = "if nontext(before)!=nontext(after):raise ValueError('Frozen native chart geometry or paint changed.')"


def preserve_fitter_lines(source):
    if source.count(FITTER_OLD) != 1 or source.count(FROZEN_ASSERTION) != 1:
        raise ValueError("The frozen fitter no longer matches the reviewed line-paint contract.")
    changed=source.replace(FITTER_OLD,FITTER_NEW)
    if changed.replace(FITTER_NEW,FITTER_OLD)!=source or changed.count(FROZEN_ASSERTION)!=1:
        raise ValueError("The frozen chart assertion must remain byte-identical.")
    return changed


def preserve_enrichment_lines(source):
    if source.count(ENRICH_OLD)!=1:
        raise ValueError("The frozen enrichment no longer matches the reviewed line-paint contract.")
    changed=source.replace(ENRICH_OLD,ENRICH_NEW)
    if changed.replace(ENRICH_NEW,ENRICH_OLD)!=source:
        raise ValueError("Enrichment changes exceed the single reviewed predicate.")
    return changed


def isolated_enrichment(module):
    original=inspect.getsource(module.enrich_candidates)
    changed=preserve_enrichment_lines(original)
    scope=dict(module.enrich_candidates.__globals__)
    exec(compile(changed,str(ADAPTER)+":isolated_enrichment","exec"),scope)
    return scope["enrich_candidates"], dict(
        source_path=str(Path(module.__file__).resolve()), source_file_sha256=file_sha(module.__file__),
        original_function_sha256=digest(original), adapted_function_sha256=digest(changed),
        changed_predicates=1, module_function_monkeypatched=False)


def line_provenance(native,before,after,enrichment_record,native_before,stage2):
    native_after=file_sha(native.__file__)
    base_after=file_sha(BASE_PATH)
    enrich_after=file_sha(enrichment_record["source_path"])
    if native_after!=native_before or base_after!=EXPECTED_BASE_SHA256 or enrich_after!=enrichment_record["source_file_sha256"]:
        raise ValueError("A frozen CPU dependency changed while executing the recovery adapter.")
    return dict(schema="riskscribe.frozen_native_line_preservation_adapter.v1",
        adapter_path=str(ADAPTER),adapter_sha256=file_sha(ADAPTER),base_cpu_path=str(BASE_PATH),
        base_cpu_sha256=EXPECTED_BASE_SHA256,base_cpu_source_unchanged=True,
        frozen_native_source_path=str(Path(native.__file__).resolve()),
        frozen_native_source_sha256_before=native_before,frozen_native_source_sha256_after=native_after,
        fitter_before_line_guard_sha256=digest(before),fitter_after_line_guard_sha256=digest(after),
        base_coordinate_factory_sha256=digest(FACTORY_ORIGINAL),adapter_coordinate_factory_sha256=digest(FACTORY_ADAPTED),
        enrichment=dict(enrichment_record,source_file_sha256_after=enrich_after,used_in_this_fit=bool(stage2)),
        scope="Skip nontext line-stroke recoloring only when frozen_native_chart is true; text recoloring remains allowed",
        frozen_nontext_assertion_retained_byte_identical=FROZEN_ASSERTION in before and FROZEN_ASSERTION in after,
        canonical_checks_changed=False,geometry_guards_changed=False,metric_thresholds_changed=False,
        scale_trials_changed=False,wrapping_changed=False,provider_calls=0,
        frozen_module_functions_monkeypatched=False)


# Copy the existing coordinate factory rather than reimplementing its scale or
# wrapping policy. Its globals are shallow-copied, and only these three exact
# insertion/replacement points are permitted.
FACTORY_ORIGINAL=inspect.getsource(base.coordinate_fitter)
_factory_anchor="    def enrich(native_source,sets,background):"
_factory_insert=("    fitter_before_line_guard=source\n"
                 "    source=preserve_fitter_lines(source)\n"
                 "    safe_enrichment,enrichment_record=isolated_enrichment(m['enrichment'])\n"
                 "    frozen_native_sha_before=sha(Path(native.__file__))\n" + _factory_anchor)
_factory_call='enriched,audit=m["enrichment"].enrich_candidates(native_source,sets,background,limit=96)'
_factory_receipt='stage2_placement_enrichment=stage2,api_calls=0,**observation))'
for _anchor in (_factory_anchor,_factory_call,_factory_receipt):
    if FACTORY_ORIGINAL.count(_anchor)!=1:
        raise ValueError("The frozen coordinate factory no longer matches the reviewed adapter contract.")
FACTORY_ADAPTED=(FACTORY_ORIGINAL.replace(_factory_anchor,_factory_insert)
    .replace(_factory_call,'enriched,audit=safe_enrichment(native_source,sets,background,limit=96)')
    .replace(_factory_receipt,'stage2_placement_enrichment=stage2,api_calls=0,line_preservation_provenance=line_provenance(native,fitter_before_line_guard,source,enrichment_record,frozen_native_sha_before,stage2),**observation))'))
_factory_scope=dict(base.coordinate_fitter.__globals__,__file__=str(ADAPTER),
    preserve_fitter_lines=preserve_fitter_lines,isolated_enrichment=isolated_enrichment,line_provenance=line_provenance)
exec(compile(FACTORY_ADAPTED,str(ADAPTER)+":isolated_coordinate_factory","exec"),_factory_scope)
base.coordinate_fitter=_factory_scope["coordinate_fitter"]


def _nontext(group):
    group=deepcopy(group)
    for parent in list(group.iter()):
        for node in list(parent):
            if node.get("data-text") is not None:parent.remove(node)
    return ET.tostring(group)


def xml_fixture(case_info_path,candidate_geometry_path):
    """Read-only fixture on saved candidate metadata; no raster/fit/API work."""
    info=json.loads(Path(case_info_path).read_text(encoding="utf-8-sig"))
    root=ET.parse(info["cache"]["source_svg"]).getroot()
    packet=json.loads(next(node.text for node in root if node.tag.rsplit("}",1)[-1]=="metadata" and node.get("id")=="riskscribe-manifest"))
    groups={node.get("data-content-id"):node for node in root.iter() if node.get("data-content-id")}
    candidates=json.loads(Path(candidate_geometry_path).read_text(encoding="utf-8-sig"))
    component=SimpleNamespace(chart={"native_reflow_kind":"horizontal-bar"})
    tag=lambda node:node.tag.rsplit("}",1)[-1]
    engine=SimpleNamespace(tag=tag)
    records=[]
    for chart in packet["manifest"]["content"]:
        if chart.get("kind")!="chart" or chart.get("chart_type")!="bar" or chart.get("encoding",{}).get("orientation")!="horizontal":continue
        identity=chart["id"];before=groups[identity]
        lines=[node for node in before.iter() if tag(node)=="line" and node.get("stroke")]
        choices=[row for row in candidates.get(identity,[]) if row.get("native_reflow",{}).get("frozen_native_chart")
                 and any(node.get("stroke")!=row["ink"] for node in lines)]
        if not choices:continue
        row=min(choices,key=lambda item:item["score"]);ink=row["ink"];after=deepcopy(before);text_count=0
        for node in after.iter():
            if node.get("data-text") is not None:node.set("fill",ink);text_count+=1
            scope=dict(component=component,e=engine,native=SimpleNamespace(e=engine),node=node,ink=ink,
                reflow_audit={"frozen_native_chart":True},row={"native_reflow":{"frozen_native_chart":True}})
            exec(FITTER_NEW,scope)
            exec(ENRICH_NEW+'\n    node.set("stroke",ink)',scope)
        assert _nontext(before)==_nontext(after),"Frozen nontext paint/geometry changed."
        assert text_count>0 and all(node.get("fill")==ink for node in after.iter() if node.get("data-text") is not None)
        # Non-frozen variants retain their existing line-styling behavior.
        ordinary=deepcopy(lines[0]);scope=dict(component=component,e=engine,node=ordinary,ink=ink,reflow_audit={"frozen_native_chart":False})
        exec(FITTER_NEW,scope);assert ordinary.get("stroke")==ink
        records.append(dict(component_id=identity,ink=ink,line_count=len(lines),text_nodes=text_count,
            frozen_nontext_bytes_exact=True,text_recolor_allowed=True,nonfrozen_line_styling_retained=True))
    if not records:raise ValueError("Fixture needs a frozen horizontal-bar candidate with a differently colored source line.")
    native_path=HERE.parent/"adaptive_decoration_v2/adaptive_native.py"
    source=native_path.read_text(encoding="utf-8")
    assert preserve_fitter_lines(source).count(FROZEN_ASSERTION)==source.count(FROZEN_ASSERTION)==1
    enrichment_path=HERE.parent/"adaptive_decoration_v2/stage2_native.py"
    preserve_enrichment_lines(enrichment_path.read_text(encoding="utf-8"))
    return dict(passed=True,case_id=info["case_id"],records=records,
        frozen_assertion_byte_identical=True,base_cpu_unchanged=file_sha(BASE_PATH)==EXPECTED_BASE_SHA256,
        raster_calls=0,api_calls=0)


if __name__=="__main__":
    base.main()
