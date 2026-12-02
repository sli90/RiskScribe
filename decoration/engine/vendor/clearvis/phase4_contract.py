"""Phase 4 immutable-data and mutable-decoration contracts."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from .phase3_fact_packet import validate_fact_packet

class Phase4InputError(ValueError):
    """Raised when the renderer handoff is incomplete or unsafe."""


IMMUTABLE_BINDING_FIELDS = {
    "binding_id",
    "story_order_index",
    "story_role",
    "story_role_id",
    "communicative_job",
    "block_id",
    "block_type",
    "required",
    "status",
    "content_summary",
    "content_payload",
    "source",
    "provenance_class",
    "fact_ids",
    "claim_tags",
    "presentation",
    "narrative_authority",
    "heading",
    "guidance_mode",
}


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise Phase4InputError(f"Expected a JSON object in {path}.")
    return payload


def validate_step5_payload(step5_payload: dict[str, Any]) -> None:
    if step5_payload.get("status") != "scaffold_bound":
        raise Phase4InputError("Phase 4 requires a Step 5 payload with status 'scaffold_bound'.")
    if not (step5_payload.get("handoff") or {}).get("ready_for_renderer"):
        raise Phase4InputError("Step 5 did not mark the scaffold as ready for the renderer.")
    audit = step5_payload.get("coverage_audit") or {}
    if audit.get("status") != "pass" or audit.get("missing_required_blocks"):
        raise Phase4InputError("Step 5 coverage must pass before rendering.")
    bindings = step5_payload.get("content_bindings") or []
    if not bindings:
        raise Phase4InputError("Step 5 contains no content bindings.")
    for binding in bindings:
        if binding.get("required") and binding.get("status") != "bound":
            raise Phase4InputError(
                f"Required binding '{binding.get('binding_id')}' is not bound."
            )
        if binding.get("status") == "bound" and not (binding.get("region") or {}).get("bbox_norm"):
            raise Phase4InputError(
                f"Bound binding '{binding.get('binding_id')}' has no normalized region."
            )


def extract_data_context(step2_payload: dict[str, Any] | None) -> dict[str, Any]:
    if not step2_payload:
        return {"targets": {}, "resolved_county": None, "retrieval_status": "not_provided"}
    retrieval = step2_payload.get("retrieval") or {}
    payload = retrieval.get("payload") or {}
    data_retrieval = payload.get("data_retrieval") or {}
    return {
        "targets": deepcopy(data_retrieval.get("targets") or {}),
        "resolved_county": deepcopy(data_retrieval.get("resolved_county")),
        "resolved_counties": deepcopy(data_retrieval.get("resolved_counties") or []),
        "retrieval_status": data_retrieval.get("status") or "unknown",
        "fact_packet": deepcopy(step2_payload.get("fact_packet")),
        "narrative_contract": deepcopy(step2_payload.get("narrative_contract")),
    }


def required_data_targets(step5_payload: dict[str, Any]) -> set[str]:
    targets: set[str] = set()
    for binding in step5_payload.get("content_bindings") or []:
        if binding.get("block_type") not in {"chart", "secondary_chart", "mini_chart", "map"}:
            continue
        payload = binding.get("content_payload") or {}
        if isinstance(payload, dict):
            targets.update(str(item) for item in payload.get("source_targets") or [] if item)
        source = binding.get("source")
        if isinstance(source, str) and source:
            targets.add(source)
        elif isinstance(source, list):
            targets.update(str(item) for item in source if item)
    return targets


def validate_data_context(step5_payload: dict[str, Any], data_context: dict[str, Any]) -> None:
    targets = data_context.get("targets") or {}
    missing = []
    for target_id in sorted(required_data_targets(step5_payload)):
        target = targets.get(target_id) or {}
        if target.get("status") == "ok" and target.get("records"):
            continue
        missing.append(target_id)
    visual_data_required = any(
        binding.get("block_type") in {"chart", "secondary_chart", "mini_chart", "map"}
        and binding.get("required")
        for binding in step5_payload.get("content_bindings") or []
    )
    if visual_data_required and missing:
        raise Phase4InputError(
            "Immutable records are unavailable for required visual targets: " + ", ".join(missing)
        )

    fact_packet = data_context.get("fact_packet")
    narrative_contract = data_context.get("narrative_contract")
    if fact_packet:
        try:
            validate_fact_packet(fact_packet)
        except ValueError as exc:
            raise Phase4InputError(f"Invalid immutable FactPacket: {exc}") from exc
        expected_packet_hash = step5_payload.get("fact_packet_sha256")
        if expected_packet_hash and expected_packet_hash != fact_packet.get("packet_sha256"):
            raise Phase4InputError("Step 5 and Step 2 reference different FactPackets.")
    if narrative_contract:
        plan = narrative_contract.get("plan") or {}
        expected_plan_hash = str(narrative_contract.get("plan_sha256") or "")
        if not expected_plan_hash or expected_plan_hash != sha256_json(plan):
            raise Phase4InputError("NarrativePlan hash mismatch.")
        if (narrative_contract.get("validation") or {}).get("status") != "pass":
            raise Phase4InputError("NarrativePlan did not pass deterministic verification.")
        if fact_packet and narrative_contract.get("fact_packet_sha256") != fact_packet.get("packet_sha256"):
            raise Phase4InputError("NarrativePlan was generated from a different FactPacket.")
        step5_plan_hash = step5_payload.get("narrative_plan_sha256")
        if step5_plan_hash and step5_plan_hash != expected_plan_hash:
            raise Phase4InputError("Step 5 and Step 2 reference different NarrativePlans.")


def immutable_registry(
    step5_payload: dict[str, Any],
    data_context: dict[str, Any],
) -> dict[str, Any]:
    bindings = []
    for binding in step5_payload.get("content_bindings") or []:
        bindings.append(
            {
                key: deepcopy(binding.get(key))
                for key in IMMUTABLE_BINDING_FIELDS
                if key in binding
            }
        )
    targets = {}
    for target_id, target in sorted((data_context.get("targets") or {}).items()):
        targets[target_id] = {
            "status": target.get("status"),
            "target_id": target.get("target_id") or target_id,
            "records": deepcopy(target.get("records") or []),
            "source": deepcopy(target.get("source")),
            "resolved_county": deepcopy(target.get("resolved_county")),
            "summary": deepcopy(target.get("summary")),
            "semantic_quality": deepcopy(target.get("semantic_quality")),
            "authoritative_attempt": deepcopy(target.get("authoritative_attempt")),
        }
    registry = {
        "story_order": deepcopy(step5_payload.get("story_order") or []),
        "content_bindings": bindings,
        "data_targets": targets,
        "resolved_county": deepcopy(data_context.get("resolved_county")),
        "resolved_counties": deepcopy(data_context.get("resolved_counties") or []),
        "fact_packet": deepcopy(data_context.get("fact_packet")),
        "narrative_contract": deepcopy(data_context.get("narrative_contract")),
    }
    return registry
