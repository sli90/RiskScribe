"""CPU-only preparation, observed-surface fitting and exact seam composition.

No provider clients or model calls live here. All outputs belong to a new run;
the original twenty canonical packets and frozen implementations are read-only.
Public functions return JSON-safe receipts. The CLI isolates heavy imports.
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
from copy import deepcopy
import hashlib
import importlib.util
import inspect
import json
import math
import os
from pathlib import Path
import shutil
from typing import Any

HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parents[1]
UNIFIED = HERE.parent / "unified_editorial_pipeline"
ADAPTIVE = HERE.parent / "adaptive_decoration_v2"
SOURCE_RUN = PIPELINE / "outputs/automatic_20_cases_20261125_run03"
_MODULES = None


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".writing")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def modules():
    global _MODULES
    if _MODULES is None:
        # Use the already-established isolated loader, not a historical runner.
        route = _load("_full_pipeline_route_a_cpu", UNIFIED / "route_a.py")
        frozen = route._frozen_modules()
        search = list(sys.path)
        try:
            sys.path.insert(0, str(UNIFIED))
            router = _load("_full_pipeline_router", UNIFIED / "router.py")
            layout = _load("_full_pipeline_layout", UNIFIED / "layout.py")
            spread_native = _load("_full_pipeline_spread_native", UNIFIED / "native.py")
        finally:
            sys.path[:] = search
        _MODULES = dict(**frozen, route=route, router=router, layout=layout, spread_native=spread_native)
    return _MODULES


def policy():
    value = modules()["native"]._policy()
    # Same bounded observation inventory for both provider arms, all cases.
    # Acceptance thresholds and geometry/font-floor rules are unchanged.
    value["surface_detection"] = dict(value.get("surface_detection", {}),
        candidate_limit=12, candidate_pool_limit=128, grid_pixels=8)
    value["solver_seconds"] = 30
    return value


def policy_receipt():
    p = policy()
    return dict(policy=p, policy_sha256=hashlib.sha256(canonical(p)).hexdigest(),
        font_floor_relaxation=.15, detector_candidate_limit=12,
        detector_candidate_pool_limit=128, stage2_extra_translations_limit=96,
        observation_grid_pixels=8, solver_seconds=30,
        joint_repair_planner_solver_seconds=modules()["native"]._policy().get("solver_seconds"),
        spatial_pocket_supplement="unchanged observed-mask implementation",
        thresholds_relaxed=False, identical_for_both_arms=True, per_case_rules=False,
        coordinate_variant_adapter="source-unit-wrap-v1; retain original trial, full-scale, native-fit scale, bounded 0.85 progression and existing floor")


def _source_unit_trials(iw, ih, sw, sh, floor, configured):
    """Wrap scaled non-body variants in source coordinates, not final pixels."""
    maximum=min(1.,max(0.,sw-4-1e-7)/max(1.,iw),max(0.,sh-4-1e-7)/max(1.,ih))
    values=[1.,maximum,float(floor)]+[float(v) for v in configured if isinstance(v,(int,float)) and not isinstance(v,bool)]
    value=1.
    for _ in range(12):
        value*=.85
        if value<floor:break
        values.append(value)
    scales=[]
    for value in values:
        if value<=0 or value>1 or value+1e-8<floor:continue
        if not any(abs(value-old)<1e-12 for old in scales):scales.append(value)
    # Retain the frozen fitter's original automatic-scale/wrap candidate too.
    return [None]+sorted(scales,reverse=True)


def _unwrapped_fits(role, scale, ink_box, sw, sh):
    return (role!="body" and scale is not None and
        math.ceil(ink_box[2]*scale)+4<=sw and math.ceil(ink_box[3]*scale)+4<=sh)


def _coordinate_variant(source,component,original,ink_box,wrap_width,body_height,scale,sw,sh):
    if _unwrapped_fits(component.role,scale,ink_box,sw,sh):
        return deepcopy(original),list(ink_box),dict(chart_plot_compacted=False,
            outlined_wordwrap_applied=False,body_paragraph_reflow_applied=False,
            frozen_native_chart=bool(component.chart),plot_width_factor=1.,
            original_unwrapped_group_retained=True,coordinate_variant_adapter="source-unit-wrap-v1")
    return modules()["native"]._native_variant(source,component,original,ink_box,wrap_width,body_height)


def coordinate_fitter(*, stage2=False):
    """Isolated frozen-function copy; no historical module/global is modified.

    The old automatic trial remains. Additional bounded scale trials divide
    wrap width by their declared scale and retain complete unwrapped groups
    whenever their measured native alpha dimensions fit at that scale.
    """
    m=modules();native=m["native"];original=inspect.getsource(native.fit_artwork)
    replacements={
        "            else:trials=[None]": "            else:trials=source_unit_trials(iw,ih,sw,sh,_font_floor(component,manifest,layout,minimum_floor_relaxation,source_font_sizes,policy),policy.get('font_scales',[]))",
        "                variant_key=(component.id,round(wrap_width,8))": "                variant_key=(component.id,round(wrap_width,8),unwrapped_fits(component.role,requested_scale,ink_box,sw,sh))",
        "_native_variant(source,component,original,ink_box,wrap_width,layout.get('body_font_size'))": "coordinate_variant(source,component,original,ink_box,wrap_width,layout.get('body_font_size'),requested_scale,sw,sh)",
    }
    source=original
    for anchor,replacement in replacements.items():
        if source.count(anchor)!=1:raise ValueError("Frozen fitter coordinate-hook contract changed.")
        source=source.replace(anchor,replacement)
    observation={}
    if stage2:
        anchor="    save(fit/'candidate_geometry.json',"
        if source.count(anchor)!=1:raise ValueError("Frozen fitter Stage-2 hook contract changed.")
        source=source.replace(anchor,"    candidate_sets = coordinate_stage2_hook(source,candidate_sets,background)\n"+anchor)
    def enrich(native_source,sets,background):
        enriched,audit=m["enrichment"].enrich_candidates(native_source,sets,background,limit=96)
        observation.update(components=audit)
        return enriched
    scope=dict(native.fit_artwork.__globals__,source_unit_trials=_source_unit_trials,
        unwrapped_fits=_unwrapped_fits,coordinate_variant=_coordinate_variant,coordinate_stage2_hook=enrich)
    exec(compile(source,str(Path(__file__).resolve())+":isolated_coordinate_fitter","exec"),scope)
    adapted=scope["fit_artwork"]
    def execute(*args,**kwargs):
        try:return adapted(*args,**kwargs)
        finally:
            folder=Path(args[2] if len(args)>2 else kwargs["fit_dir"])
            if folder.is_dir():
                save(folder/"coordinate_adapter.json",dict(schema="riskscribe.native_source_unit_coordinate_adapter.v1",
                    original_function_sha256=hashlib.sha256(original.encode()).hexdigest(),
                    adapted_function_sha256=hashlib.sha256(source.encode()).hexdigest(),
                    frozen_source_file_sha256=sha(Path(native.__file__)),frozen_module_modified=False,
                    source_wrap_width_divided_by_explicit_scale=True,unwrapped_native_group_preserved=True,
                    original_trial_retained=True,font_floor_or_contrast_thresholds_changed=False,
                    stage2_placement_enrichment=stage2,api_calls=0,**observation))
    return execute


def _destination(path):
    path = Path(path).resolve()
    if not path.is_relative_to((PIPELINE / "outputs").resolve()) or path.is_relative_to(SOURCE_RUN.resolve()):
        raise ValueError("CPU outputs must be in a new pipeline output directory.")
    protected = [PIPELINE / "outputs" / name for name in
        ("automatic_20_cases_20261126_run06", "unified_20_cases_unattended_20261127_v1",
         "background_model_comparison_20261128_v1", "background_model_comparison_20261128_low_tier_v1")]
    if any(path == p.resolve() or path.is_relative_to(p.resolve()) for p in protected):
        raise ValueError("Prior experiment outputs are read-only.")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _metadata(root):
    rows = [n for n in root if n.tag.rsplit("}", 1)[-1] == "metadata" and n.get("id") == "riskscribe-manifest"]
    if len(rows) != 1:
        raise ValueError("Exactly one canonical metadata block is required.")
    return rows[0]


def _working_packet(original_cache, plan, outdir):
    """Expanded fitter metadata is local; published metadata stays original."""
    m = modules(); n = m["native"]; e = n.e
    original_root = e.SafeET.fromstring(Path(original_cache["source_svg"]).read_bytes())
    original_packet = json.loads(_metadata(original_root).text)
    # Reuse certified surface removal and the exact unchanged native groups.
    direction = read(original_cache["art_direction_path"])
    _, _, _, _, _, styles, groups = m["spread_native"]._build(original_cache, plan, direction)
    rows = {row["component_id"]: row for row in plan["components"]}
    page = e.canvas(int(plan["width"]), int(plan["height"]))
    page.append(e.el("metadata", {"id": "riskscribe-manifest"}, "{}"))
    for node in original_root:
        if e.tag(node) in {"defs", "style"}:
            page.append(deepcopy(node))
    bridge = []
    for identity, group in groups.items():
        copied = deepcopy(group)
        dx, dy = map(float, rows[identity]["translation"])
        before_transform = copied.get("transform")
        prefix = f"translate({dx:.12g} {dy:.12g})"
        copied.set("transform", prefix + (" " + before_transform if before_transform else ""))
        witness = deepcopy(copied)
        if before_transform is None:
            witness.attrib.pop("transform", None)
        else:
            witness.set("transform", before_transform)
        exact = e.raw(witness) == e.raw(group)
        bridge.append(dict(component_id=identity, translation=[dx,dy],
            intrinsic_native_group_bytes_exact=exact, no_scale=True,
            stripped_source_group_sha256=hashlib.sha256(e.raw(group)).hexdigest()))
        page.append(copied)
    # The validator reads the actual SVG canvas, independently of metadata's
    # original canvas. It checks original metadata exactly against the final.
    _metadata(page).text = json.dumps(original_packet, sort_keys=True, ensure_ascii=False)
    reference = outdir / "expanded_validation_reference.svg"
    reference.write_bytes(e.raw(page))
    working_packet = deepcopy(original_packet)
    manifest, layout = working_packet["manifest"], working_packet["layout"]
    manifest["canvas"] = dict(manifest["canvas"], width=int(plan["width"]), height=int(plan["height"]))
    manifest["content_manifest_sha256"] = hashlib.sha256(canonical({k:v for k,v in manifest.items() if k != "content_manifest_sha256"})).hexdigest()
    working_packet["content_hash"] = hashlib.sha256(canonical(manifest)).hexdigest()
    layout["content_sha256"] = working_packet["content_hash"]
    layout["boxes"] = {identity: list(row["new_box"]) for identity,row in rows.items()}
    layout["layout_sha256"] = hashlib.sha256(canonical({k:v for k,v in layout.items() if k != "layout_sha256"})).hexdigest()
    _metadata(page).text = json.dumps(working_packet, sort_keys=True, ensure_ascii=False)
    working_svg = outdir / "expanded_working_source.svg"
    working_svg.write_bytes(e.raw(page))
    prepared = outdir / "working_prepared"
    # The historical packet writer imports its art-direction context builder by
    # a public module name. Bind only that local CPU import during preparation.
    search=list(sys.path);prior_direction=sys.modules.pop("art_direction",None)
    try:
        sys.path.insert(0,str(HERE.parent/"generalized_template_fit"))
        n.prepare_packet(working_svg, prepared, policy=policy())
    finally:
        sys.path[:]=search
        sys.modules.pop("art_direction",None)
        if prior_direction is not None:sys.modules["art_direction"]=prior_direction
    audit = dict(schema="riskscribe.full_pipeline.original_to_expanded_bridge.v1",
        passed=all(row["intrinsic_native_group_bytes_exact"] for row in bridge),
        source_svg_sha256=original_cache["source_svg_sha256"], working_source_sha256=sha(working_svg),
        validation_reference_sha256=sha(reference), original_metadata_sha256=hashlib.sha256(canonical(original_packet)).hexdigest(),
        validation_reference_metadata_exact=json.loads(_metadata(e.SafeET.fromstring(reference.read_bytes())).text)==original_packet,
        canonical_content_records_unchanged=manifest["content"]==original_packet["manifest"]["content"],
        typography_unchanged=manifest.get("typography")==original_packet["manifest"].get("typography"),
        component_bridges=bridge, certified_surface_removal=styles["components"],
        fitting_metadata_changes_only=["canvas", "layout_boxes", "dependent_integrity_hashes"], api_calls=0)
    audit["passed"] = bool(audit["passed"] and audit["validation_reference_metadata_exact"] and audit["canonical_content_records_unchanged"] and audit["typography_unchanged"])
    save(outdir / "original_to_expanded_audit.json", audit)
    if not audit["passed"]:
        raise ValueError("Expanded working packet is not a faithful source bridge.")
    cache = dict(original_cache, prepared_dir=str(prepared), source_svg=str(prepared/"inputs/infographic.svg"),
                 source_svg_sha256=sha(prepared/"inputs/infographic.svg"), artworks=[])
    return cache, str(reference), str(outdir/"original_to_expanded_audit.json")


def prepare_case(case_id, outdir):
    """Prepare one of the existing canonical twenty; never use old paintings."""
    if case_id not in {f"case_{i:02d}" for i in range(1,21)}:
        raise ValueError("Expected an existing canonical case_01 through case_20.")
    outdir = _destination(outdir)
    saved = outdir / "case_info.json"
    if saved.is_file():
        info = read(saved)
        if info["case_id"] != case_id or sha(info["original_cache"]["source_svg"]) != info["original_cache"]["source_svg_sha256"]:
            raise ValueError("A prepared case belongs to different canonical content.")
        if sha(info["guide_path"])!=info["guide_sha256"] or sha(info["cache"]["source_svg"])!=info["cache"]["source_svg_sha256"]:
            raise ValueError("Prepared guide or native working source changed.")
        return info
    m = modules()
    # Read-only provenance validation; the old paintings are not passed to fit.
    common = _load("_full_pipeline_common", UNIFIED/"common.py")
    original = common.source_cache(SOURCE_RUN, case_id)
    original = {k:v for k,v in original.items() if k != "artworks"}
    route = m["router"].inspect_prepared(original["prepared_dir"], case_id)
    if route["route"] == m["router"].ROUTE_B:
        plan = m["layout"].plan_spread(original, outdir/"layout")
        cache, reference, bridge = _working_packet(original, plan, outdir)
        guide = Path(plan["blueprint"]["path"])
    else:
        plan = m["route"].inplace_plan(original)
        cache = dict(original, artworks=[])
        reference, bridge = original["source_svg"], None
        from PIL import Image, ImageDraw
        guide = outdir/"layout_blueprint.png"
        image = Image.new("RGB", (plan["width"],plan["height"]), "#A1BBB2")
        drawer = ImageDraw.Draw(image)
        for row in plan["components"]:
            x,y,w,h = row["quiet_box"]
            drawer.rectangle((x,y,x+w-1,y+h-1), fill="#F6EFDC")
        image.save(guide)
    clean_guide = outdir/"layout_guide.png"
    if guide.resolve() != clean_guide.resolve():shutil.copyfile(guide,clean_guide)
    save(outdir/"layout_plan.json", plan)
    info = dict(schema="riskscribe.full_pipeline.cpu_case.v1", case_id=case_id,
        route=route["route"], routing=route, plan=plan, original_cache=original, cache=cache,
        original_source_svg=original["source_svg"], original_source_svg_sha256=original["source_svg_sha256"],
        validation_source_svg=reference, validation_source_svg_sha256=sha(reference),
        original_to_expanded_audit_path=bridge, native_canvas=[plan["width"],plan["height"]],
        guide_path=str(clean_guide), guide_sha256=sha(clean_guide),
        guide_contains_text=False, guide_contains_chart_marks=False, old_artwork_reused=False,
        guide_render_method="Fresh CPU semantic footprints and scenic masks only; no SVG text, numbers, glyphs, labels or chart marks rasterized",
        guide_generator_source=str(UNIFIED/"layout.py") if route["route"]==m["router"].ROUTE_B else str(Path(__file__).resolve()),
        policy=policy_receipt(), api_calls=0)
    save(saved,info)
    return info


def bind_direction(case_info, direction_path, outdir):
    """Bind a provider's fresh theme without changing shared native geometry."""
    info=read(case_info) if isinstance(case_info,(str,Path)) else deepcopy(case_info)
    outdir=_destination(outdir);direction_path=Path(direction_path).resolve()
    direction=read(direction_path)
    if not isinstance(direction,dict):raise ValueError("A structured profile art direction is required.")
    before_geometry=hashlib.sha256(canonical(info["plan"])).hexdigest()
    info["cache"]=dict(info["cache"],art_direction_path=str(direction_path),art_direction_sha256=sha(direction_path))
    info.update(active_art_direction_path=str(direction_path),active_art_direction_sha256=sha(direction_path),
        direction_bound=True,shared_layout_geometry_sha256=before_geometry,
        native_ink_authority="Actual painted-surface samples plus unchanged canonical-series hue-preserving contrast synchronization",
        working_geometry_rebuilt_for_palette=False,
        working_group_paint_source="Exact canonical groups captured before preparation palette edits")
    if sha(info["guide_path"])!=info["guide_sha256"] or sha(info["cache"]["source_svg"])!=info["cache"]["source_svg_sha256"]:
        raise ValueError("Shared guide or working source changed during profile theme binding.")
    save(outdir/"case_info.json",info)
    return info


def _inside(inner, outer):
    x,y,w,h=map(float,inner);a,b,c,d=map(float,outer)
    return x>=a-.01 and y>=b-.01 and x+w<=a+c+.01 and y+h<=b+d+.01


def _containment(fit_dir):
    """Selected boxes must originate in actually observed quiet rectangles."""
    fit_dir=Path(fit_dir); detection=read(fit_dir/"surface_detection.json")
    rows=read(fit_dir/"fit_plan.json"); findings=[]
    for row in rows:
        candidates=detection["components"][row["component_id"]]["candidates"]
        observed=any(list(c["box"])==list(row["surface_box"]) and c.get("inscribed_in_usable_mask") is True for c in candidates)
        findings.append(dict(component_id=row["component_id"], surface_box=row["surface_box"],native_box=row["box"],
            surface_observed_not_assumed=observed, complete_component_inside_surface=_inside(row["box"],row["surface_box"])))
    return dict(passed=bool(findings) and all(r["surface_observed_not_assumed"] and r["complete_component_inside_surface"] for r in findings),
                method="Exact selected rectangle membership in actual artwork quiet-mask detections; full native box containment",components=findings)


def _publish_original_metadata(info, synced, fitted, artwork, outdir):
    """Publish new bytes, rerender, and revalidate after restoring metadata."""
    m=modules(); n=m["native"]; e=n.e; independent=m["independent"]
    final=outdir/"validated_candidate";final.mkdir(parents=True,exist_ok=False)
    for name in ("fit_plan.json","validation_report.json"):
        shutil.copyfile(Path(synced)/name,final/name)
    root=e.SafeET.fromstring((Path(synced)/"final_infographic.svg").read_bytes())
    original=e.SafeET.fromstring(Path(info["original_source_svg"]).read_bytes())
    _metadata(root).text=_metadata(original).text
    svg=final/"final_infographic.svg";svg.write_bytes(e.raw(root))
    source,_=n.load_source(info["cache"]["prepared_dir"])
    browser=m["base"].render_and_validate(svg,final/"final_infographic.png",source,read(final/"fit_plan.json"))
    save(final/"browser_validation.json",browser)
    proof=independent.validate_fit(final,info["validation_source_svg"],artwork)
    original_packet=json.loads(_metadata(original).text)
    final_packet=json.loads(_metadata(e.SafeET.fromstring(svg.read_bytes())).text)
    bridge=read(info["original_to_expanded_audit_path"]) if info.get("original_to_expanded_audit_path") else None
    source_still_exact=sha(info["original_source_svg"])==info["original_source_svg_sha256"]
    reference_still_exact=sha(info["validation_source_svg"])==info["validation_source_svg_sha256"]
    bridge_bound=bridge is None or (bridge.get("passed") and bridge.get("source_svg_sha256")==info["original_source_svg_sha256"])
    original_audit=dict(passed=bool(original_packet==final_packet and source_still_exact and reference_still_exact and bridge_bound),
        original_source_svg_sha256=sha(info["original_source_svg"]),final_svg_sha256=sha(svg),
        original_source_still_exact=source_still_exact,validation_reference_still_exact=reference_still_exact,
        exact_original_metadata=original_packet==final_packet,source_to_working_bridge=bridge,
        independent_native_proof_path=str(final/"independent_pixel_validation.json"),
        validation_reference_sha256=sha(info["validation_source_svg"]),api_calls=0)
    save(final/"original_canonical_audit.json",original_audit)
    return final,proof,original_audit


def fit_case(case_info, artwork, outdir, *, surface_overrides=None, stage2=False):
    info=read(case_info) if isinstance(case_info,(str,Path)) else case_info
    outdir=_destination(outdir);artwork=Path(artwork).resolve();m=modules();n=m["native"]
    from PIL import Image
    with Image.open(artwork) as image:
        if list(image.size)!=info["native_canvas"]:raise ValueError("Artwork must match the prepared native canvas exactly.")
    if sha(info["original_source_svg"])!=info["original_source_svg_sha256"]:raise ValueError("Original canonical source changed.")
    if sha(info["validation_source_svg"])!=info["validation_source_svg_sha256"]:raise ValueError("Validation reference changed.")
    p=deepcopy(info["policy"]["policy"])
    if hashlib.sha256(canonical(p)).hexdigest()!=info["policy"]["policy_sha256"]:
        raise ValueError("The common CPU policy differs from its frozen receipt.")
    if sha(info["cache"]["source_svg"])!=info["cache"]["source_svg_sha256"]:
        raise ValueError("Working native source changed.")
    if surface_overrides:p["stage2_surface_overrides"]=surface_overrides
    fitted=outdir/"observed_surface_fit"
    if fitted.exists():raise ValueError("Preserve the existing fit; use a new output directory.")
    fitter=coordinate_fitter(stage2=stage2)
    infrastructure_error=None
    try:
        with m["base"].exact_raster_cache(n.e):
            native_fit=fitter(artwork,info["cache"]["prepared_dir"],fitted,.15,policy=p,allow_relaxation=True)
    except Exception as exc:
        infrastructure_error=f"{type(exc).__name__}: {exc}"
        native_fit=dict(passed=False,status="diagnostic_error",reason="cpu_fitting_or_renderer_error",error=infrastructure_error)
    failures=list(dict.fromkeys(native_fit.get("unresolved_components") or [r["component_id"] for r in native_fit.get("failures",[])]))
    all_ids=list(read(Path(info["cache"]["prepared_dir"])/"structural_layout.json")["boxes"])
    result=dict(schema="riskscribe.full_pipeline.cpu_fit.v1",case_id=info["case_id"],route=info["route"],passed=False,
        status="unapproved",fit_dir=str(fitted),artwork_path=str(artwork),artwork_sha256=sha(artwork),
        native_fit=native_fit,unresolved_components=failures,policy=info["policy"],
        repair_requested_components=list(failures),
        api_calls=0,original_position_fallback_used=False,stage2=stage2,
        infrastructure_error=infrastructure_error,repair_eligible=infrastructure_error is None,
        selected_browser_environment=os.environ.get("CHROME_PATH","default local Chromium selection"),
        final_png_path=None,final_svg_path=None,independent_validation=None)
    geometry_path=fitted/"candidate_geometry.json"
    result["candidate_inventory"]={identity:len(rows) for identity,rows in read(geometry_path).items()} if geometry_path.is_file() else {}
    if native_fit.get("passed"):
        containment=_containment(fitted);result["painted_surface_containment"]=containment
        if not containment["passed"]:
            result["repair_requested_components"]=[row["component_id"] for row in containment["components"]
                if not row["surface_observed_not_assumed"] or not row["complete_component_inside_surface"]]
        if containment["passed"]:
            for index,target in enumerate((6.,9.,15.),1):
                synced=outdir/f"ink_{index:02d}"
                try:
                    ink=m["ink"].synchronize_ink(info["cache"]["source_svg"],fitted,synced,artwork,
                                                 target_ratio=target,quantitative_target_ratio=target)
                except Exception as exc:
                    result.update(infrastructure_error=f"{type(exc).__name__}: {exc}",repair_eligible=False)
                    break
                if not (ink.get("passed") or ink.get("status")=="passed"):continue
                # Working metadata is valid for the fitter; exact original metadata
                # is restored before the final independent validation and review.
                try:
                    final,proof,audit=_publish_original_metadata(info,synced,fitted,artwork,outdir/f"publication_{index:02d}")
                except Exception as exc:
                    result.update(infrastructure_error=f"{type(exc).__name__}: {exc}",repair_eligible=False)
                    break
                result.update(independent_validation=proof,independent_proof_path=str(final/"independent_pixel_validation.json"),
                    original_canonical_audit=audit,canonical_audit_path=str(final/"original_canonical_audit.json"),
                    validation_source_svg=info["validation_source_svg"],final_png_path=str(final/"final_infographic.png"),
                    final_svg_path=str(final/"final_infographic.svg"),validated_candidate_folder=str(final))
                if proof.get("passed") and audit["passed"]:
                    result.update(passed=True,status="native_validated_review_pending",unresolved_components=[])
                    break
                local_failures=[]
                for row in proof.get("components",[]):
                    if (not row.get("text_bounds_inside_observed_surface",True) or
                        row.get("text_contrast",{}).get("passed") is False or
                        any(mark.get("contrast",{}).get("passed") is False or
                            mark.get("bounds_inside_observed_surface") is False for mark in row.get("quantitative_contrast",[]))):
                        local_failures.append(row["component_id"])
                if local_failures:result["repair_requested_components"]=local_failures
    if not result["passed"] and not result["unresolved_components"]:
        result["unresolved_components"]=all_ids
    save(outdir/"fit_result.json",result)
    return result


def prepare_repair(case_info, fit, artwork, direction, outdir):
    info=read(case_info) if isinstance(case_info,(str,Path)) else case_info
    fit=read(fit) if isinstance(fit,(str,Path)) else fit
    direction=read(direction) if isinstance(direction,(str,Path)) else direction
    outdir=_destination(outdir);m=modules();artwork=Path(artwork).resolve()
    if fit.get("repair_eligible") is False:raise ValueError("Retry the CPU infrastructure before spending an image repair call.")
    if sha(artwork)!=fit["artwork_sha256"]:raise ValueError("Repair source differs from the fitted painting.")
    if fit.get("passed"):raise ValueError("A passing native fit needs no repair.")
    # A global packing miss does not mean every component needs new paper.
    # Empty mandatory targets let the joint planner minimize added repairs.
    unresolved=fit.get("repair_requested_components",fit["unresolved_components"])
    ocr=m["route"]._ocr(dict(info["cache"],source_case=str(outdir)),dict(path=str(artwork),sha256=sha(artwork),attempt=1))
    ocr_targets=[dict(component_id=f"ocr_{i:03d}",box=row["box"],text=row.get("text","")) for i,row in enumerate(ocr.get("detections",[]))]
    enriched=outdir/"planning_fit"
    with m["base"].exact_raster_cache(m["native"].e):
        coordinate_fitter(stage2=True)(artwork,info["cache"]["prepared_dir"],enriched,.15,policy=info["policy"]["policy"],allow_relaxation=True)
    target=m["planner"].plan_rescue(info["cache"]["prepared_dir"],enriched,unresolved,
        ocr_targets=ocr_targets,allow_additional_repairs=False,compact_targets=True)
    if target.get("status")!="planned":
        target=m["planner"].plan_rescue(info["cache"]["prepared_dir"],enriched,unresolved,
            ocr_targets=ocr_targets,allow_additional_repairs=True,compact_targets=True)
    save(outdir/"repair_plan.json",target)
    result=dict(status=target.get("status"),case_id=info["case_id"],repair_plan=target,
        original_artwork_path=str(artwork),original_artwork_sha256=sha(artwork),ocr=ocr,api_calls=0)
    if target.get("status")=="planned":
        preparation=m["seam"].prepare_rescue(artwork,target["unresolved"],target["passing"],
            outdir/"preparation",direction,ocr_targets=target.get("ocr_targets",[]),bridge_gap_pixels=45)
        result.update(status="prepared",preparation=preparation,
            seeded_artwork_path=preparation["seeded_artwork_path"],api_mask_path=preparation["api_mask_path"])
    save(outdir/"repair_preparation.json",result)
    return result


def finish_repair(case_info, repair, edited_artwork, outdir):
    info=read(case_info) if isinstance(case_info,(str,Path)) else case_info
    repair=read(repair) if isinstance(repair,(str,Path)) else repair
    outdir=_destination(outdir);m=modules()
    if repair.get("status")!="prepared":raise ValueError("A safe prepared repair is required.")
    original=Path(repair["original_artwork_path"])
    if sha(original)!=repair["original_artwork_sha256"]:raise ValueError("Original painting changed.")
    preparation=repair["preparation"]
    composition=m["seam"].compose_rescue(original,preparation["seeded_artwork_path"],edited_artwork,
        preparation,outdir/"rescued_artwork.png")
    save(outdir/"seam_composite_receipt.json",composition)
    if not composition.get("identity_proof",{}).get("passed"):
        failed=dict(schema="riskscribe.full_pipeline.cpu_fit.v1",case_id=info["case_id"],
            passed=False,approved=False,status="unapproved_seam_identity_failure",
            seam_composition=composition,composition=composition,
            unresolved_components=[row["component_id"] for row in repair["repair_plan"]["unresolved"]],
            final_png_path=None,final_svg_path=None,independent_validation=None,
            repair_eligible=False,masked_edit_called_by_cpu=False,api_calls=0)
        save(outdir/"repair_result.json",failed)
        return failed
    overrides={row["component_id"]:row["box"] for row in repair["repair_plan"]["unresolved"]}
    fit=fit_case(info,composition["output_path"],outdir/"refit",surface_overrides=overrides,stage2=True)
    fit.update(seam_composition=composition,masked_edit_called_by_cpu=False)
    save(outdir/"repair_result.json",fit)
    return fit


def diagnostic_export(case_info, artwork, direction, outdir, *, reason="unresolved_native_fit",
                      original_position_fallback=False, approved=False):
    """Optional visible failure export; never a native or editorial approval."""
    if original_position_fallback is not True or approved is not False:
        raise ValueError("Diagnostic fallback must be explicitly requested and cannot be approved.")
    info=read(case_info) if isinstance(case_info,(str,Path)) else case_info
    direction=read(direction) if isinstance(direction,(str,Path)) else direction
    outdir=_destination(outdir)
    result=modules()["spread_native"].compose(info["original_cache"],info["plan"],artwork,outdir/"diagnostic_native",direction)
    receipt=dict(schema="riskscribe.full_pipeline.unapproved_diagnostic_export.v1",case_id=info["case_id"],
        passed=False,approved=False,status="unapproved_diagnostic_original_position_fallback",
        original_position_fallback=True,original_position_fallback_used=True,
        painted_surface_containment=False,containment_verified=False,reason=reason,
        final_png_path=result.get("final_png_path"),final_svg_path=result.get("final_svg_path"),
        diagnostic_native_composition=result,api_calls=0,visual_approval_claimed=False)
    save(outdir/"diagnostic_export.json",receipt)
    return receipt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=("prepare","bind-direction","fit","prepare-repair","finish-repair","diagnostic-export"))
    parser.add_argument("--case-id");parser.add_argument("--case-info");parser.add_argument("--artwork")
    parser.add_argument("--fit");parser.add_argument("--direction");parser.add_argument("--repair")
    parser.add_argument("--edited-artwork");parser.add_argument("--outdir",required=True)
    parser.add_argument("--original-position-fallback",action="store_true")
    parser.add_argument("--reason",default="unresolved_native_fit")
    args=parser.parse_args()
    if args.command=="prepare":result=prepare_case(args.case_id,args.outdir)
    elif args.command=="bind-direction":result=bind_direction(args.case_info,args.direction,args.outdir)
    elif args.command=="fit":result=fit_case(args.case_info,args.artwork,args.outdir)
    elif args.command=="prepare-repair":result=prepare_repair(args.case_info,args.fit,args.artwork,args.direction,args.outdir)
    elif args.command=="diagnostic-export":result=diagnostic_export(args.case_info,args.artwork,args.direction,args.outdir,
        reason=args.reason,original_position_fallback=args.original_position_fallback,approved=False)
    else:result=finish_repair(args.case_info,args.repair,args.edited_artwork,args.outdir)
    print(json.dumps(result,ensure_ascii=False,allow_nan=False),flush=True)


if __name__=="__main__":main()
