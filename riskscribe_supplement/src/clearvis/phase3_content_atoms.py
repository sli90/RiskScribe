"""Deterministic immutable content atoms for ClearVis V3C."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from copy import deepcopy
from pathlib import Path
from typing import Any

from .phase3_step2_story_spec import write_json
from .phase3_step5_scaffold_binding import (
    content_payload,
    flatten_story_blocks,
    now_utc,
)
from .phase4_contract import sha256_json


VISUAL_BLOCK_TYPES = {
    "chart",
    "secondary_chart",
    "mini_chart",
    "map",
    "kpi",
    "threshold_scale",
}


def load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return payload


def _sentence_segments(text: str) -> list[str]:
    normalized = text.strip()
    if not normalized:
        return []
    return [
        segment.strip()
        for segment in re.split(r"(?<=[.!?])\s+", normalized)
        if segment.strip()
    ]


def _text_segments(block_type: str, block: dict[str, Any]) -> list[str]:
    if block_type == "checklist":
        return [str(item).strip() for item in block.get("items") or [] if str(item).strip()]
    content = block.get("content")
    if isinstance(content, list):
        return [str(item).strip() for item in content if str(item).strip()]
    if isinstance(content, str):
        if block_type in {"annotation", "action_text"}:
            return _sentence_segments(content)
        return [content.strip()] if content.strip() else []
    return []


def _warning_signal(block: dict[str, Any]) -> bool:
    values = " ".join(
        str(value or "")
        for value in (
            block.get("block_id"),
            block.get("presentation"),
            block.get("guidance_mode"),
            " ".join(str(item) for item in block.get("claim_tags") or []),
        )
    ).lower()
    return any(token in values for token in ("warning", "danger", "alert", "mandatory"))


def _atom_role(
    block_type: str,
    block: dict[str, Any],
    *,
    story_role: str,
) -> str:
    if block_type == "headline":
        return "TITLE"
    if block_type in {"checklist", "action_text"} or story_role == "action":
        return "ACTION"
    if block_type == "footer" or story_role == "source":
        return "SOURCE"
    if block_type == "kpi":
        return "STATISTIC"
    if block_type == "threshold_scale":
        return "PRIMARY_WARNING"
    if block_type in {"chart", "secondary_chart", "mini_chart"}:
        return "DATA_VISUAL"
    if block_type == "map":
        return "MAP"
    if block_type == "annotation":
        if _warning_signal(block):
            return "PRIMARY_WARNING"
        presentation = str(block.get("presentation") or "").lower()
        block_id = str(block.get("block_id") or "").lower()
        if "deck" in presentation or "deck" in block_id:
            return "THESIS"
        if "callout" in presentation or "callout" in block_id:
            return "KEY_FACT"
    return "SUPPORTING_FACT"


def _importance(role: str, *, required: bool) -> str:
    if role in {"ACTION", "PRIMARY_WARNING"}:
        return "critical" if required else "important_supporting"
    if role == "STATISTIC":
        return "critical" if required else "important_supporting"
    if role == "SOURCE":
        return "tertiary"
    return "important_supporting"


def _display_block_type(source_block_type: str, atom_role: str) -> str:
    if atom_role == "ACTION":
        return "action_text"
    return source_block_type


def _source_unit(
    *,
    block_id: str,
    block_type: str,
    segment_index: int,
    text: str | None,
    payload: Any,
) -> dict[str, Any]:
    return {
        "block_id": block_id,
        "block_type": block_type,
        "segment_index": segment_index,
        "text": text,
        "payload_sha256": sha256_json(payload),
    }


def build_content_atoms(step2_payload: dict[str, Any]) -> dict[str, Any]:
    """Expose existing semantic boundaries without rewriting any content."""

    if step2_payload.get("status") != "story_spec_ready":
        return {
            "pipeline": "clearvis_phase3_content_atoms",
            "version": "0.1.0",
            "generated_at": now_utc(),
            "status": "skipped_degraded_input",
            "reason": "Step 2 story spec is not ready.",
            "atoms": [],
        }

    atoms: list[dict[str, Any]] = []
    source_units: list[dict[str, Any]] = []
    role_counts: Counter[str] = Counter()
    reading_order = 0
    for story_block in flatten_story_blocks(step2_payload):
        block = story_block.get("block") or {}
        block_type = str(story_block.get("block_type") or "").lower()
        story_role = str(story_block.get("story_role") or "").lower()
        block_id = str(story_block.get("block_id") or "")
        required = bool(story_block.get("required"))
        role = _atom_role(block_type, block, story_role=story_role)
        text_segments = _text_segments(block_type, block)
        if not text_segments:
            immutable_payload = content_payload(block)
            text_segments = [None]
        else:
            immutable_payload = None

        for segment_index, text in enumerate(text_segments, start=1):
            role_counts[role] += 1
            atom_id = f"{role.lower()}_{role_counts[role]:02d}"
            payload = text if text is not None else deepcopy(immutable_payload)
            source_unit = _source_unit(
                block_id=block_id,
                block_type=block_type,
                segment_index=segment_index,
                text=text,
                payload=payload,
            )
            source_units.append(source_unit)
            atoms.append(
                {
                    "atom_id": atom_id,
                    "role": role,
                    "text": text,
                    "immutable_payload": deepcopy(payload),
                    "immutable_payload_sha256": source_unit["payload_sha256"],
                    "immutable": True,
                    "importance": _importance(role, required=required),
                    "reading_order": reading_order,
                    "required_order": reading_order,
                    "group_id": block_id,
                    "may_share_surface": role
                    in {"ACTION", "THESIS", "KEY_FACT", "SUPPORTING_FACT"},
                    "may_receive_icon": role in {"ACTION", "STATISTIC"},
                    "may_hide_role_heading": role == "ACTION",
                    "may_split": False,
                    "required": required,
                    "display_block_type": _display_block_type(block_type, role),
                    "source_story_order_index": story_block.get(
                        "story_order_index"
                    ),
                    "source_story_role": story_block.get("story_role"),
                    "source_story_role_id": story_block.get("story_role_id"),
                    "source_communicative_job": story_block.get(
                        "communicative_job"
                    ),
                    "source_block_id": block_id,
                    "source_block_type": block_type,
                    "source_segment_index": segment_index,
                    "source": block.get("source")
                    or block.get("source_targets")
                    or block.get("source_tables"),
                    "provenance_class": block.get("provenance_class"),
                    "fact_ids": deepcopy(block.get("fact_ids") or []),
                    "claim_tags": deepcopy(block.get("claim_tags") or []),
                    "presentation": block.get("presentation"),
                    "narrative_authority": block.get("narrative_authority"),
                    "guidance_mode": block.get("guidance_mode"),
                    "heading": block.get("heading"),
                    "source_block_snapshot_sha256": sha256_json(block),
                }
            )
            reading_order += 1

    atom_units = [
        _source_unit(
            block_id=str(atom.get("source_block_id") or ""),
            block_type=str(atom.get("source_block_type") or ""),
            segment_index=int(atom.get("source_segment_index") or 0),
            text=atom.get("text"),
            payload=atom.get("immutable_payload"),
        )
        for atom in atoms
    ]
    source_hash = sha256_json(source_units)
    atom_hash = sha256_json(atom_units)
    exact = source_units == atom_units and source_hash == atom_hash
    payload = {
        "pipeline": "clearvis_phase3_content_atoms",
        "version": "0.1.0",
        "generated_at": now_utc(),
        "status": "atoms_ready" if exact else "atom_integrity_failure",
        "method": "deterministic_existing_semantic_boundaries_v1",
        "llm_used": False,
        "atom_count": len(atoms),
        "atoms": atoms,
        "integrity": {
            "status": "pass" if exact else "fail",
            "source_unit_count": len(source_units),
            "atom_unit_count": len(atom_units),
            "source_units_sha256": source_hash,
            "atom_units_sha256": atom_hash,
            "exact_semantic_units_preserved": exact,
            "paraphrasing_allowed": False,
            "dropping_atoms_allowed": False,
            "inventing_atoms_allowed": False,
        },
        "source_contract": {
            "fact_packet_sha256": (step2_payload.get("fact_packet") or {}).get(
                "packet_sha256"
            ),
            "narrative_plan_sha256": (
                step2_payload.get("narrative_contract") or {}
            ).get("plan_sha256"),
            "story_contract_sha256": (
                step2_payload.get("provenance") or {}
            ).get("story_contract_sha256"),
        },
        "handoff": {
            "ready_for_atom_aware_layout": exact,
            "next": "Build atom-aware content signature and allocate immutable atoms.",
        },
    }
    payload["atoms_sha256"] = sha256_json(atoms)
    return payload


def validate_content_atoms(payload: dict[str, Any]) -> None:
    if payload.get("status") != "atoms_ready":
        raise ValueError("Content atoms are not ready.")
    atoms = payload.get("atoms") or []
    if not atoms:
        raise ValueError("Content atom payload is empty.")
    if len({str(atom.get("atom_id")) for atom in atoms}) != len(atoms):
        raise ValueError("Content atom IDs must be unique.")
    if [int(atom.get("reading_order") or 0) for atom in atoms] != list(
        range(len(atoms))
    ):
        raise ValueError("Content atom reading order must be contiguous and stable.")
    if any(atom.get("immutable") is not True for atom in atoms):
        raise ValueError("Every V3C atom must be immutable.")
    if (payload.get("integrity") or {}).get("status") != "pass":
        raise ValueError("Content atom integrity audit did not pass.")


def build_atom_content_signature(
    atoms_payload: dict[str, Any],
    *,
    step2_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    validate_content_atoms(atoms_payload)
    atoms = atoms_payload.get("atoms") or []
    text_atoms = [atom for atom in atoms if atom.get("text") is not None]
    actions = [atom for atom in atoms if atom.get("role") == "ACTION"]
    critical = [atom for atom in atoms if atom.get("importance") == "critical"]
    supporting = [
        atom
        for atom in atoms
        if atom.get("role") in {"THESIS", "KEY_FACT", "SUPPORTING_FACT"}
    ]
    statistics = [atom for atom in atoms if atom.get("role") == "STATISTIC"]
    sources = [atom for atom in atoms if atom.get("role") == "SOURCE"]
    visuals = [
        atom for atom in atoms if atom.get("role") in {"DATA_VISUAL", "MAP"}
    ]
    total_characters = sum(len(str(atom.get("text") or "")) for atom in text_atoms)
    action_lengths = [len(str(atom.get("text") or "")) for atom in actions]
    critical_characters = sum(
        len(str(atom.get("text") or "")) for atom in critical
    )
    roles = {str(atom.get("role") or "") for atom in atoms}
    hierarchy_levels = len(
        {
            str(atom.get("importance") or "important_supporting")
            for atom in atoms
        }
    )
    story_spec = (step2_payload or {}).get("story_spec") or {}
    target_profile = (step2_payload or {}).get("target_profile") or {}
    visual_count = int(
        float((target_profile.get("block_counts") or {}).get("visual_count") or 0)
    )
    visual_emphasis = str(story_spec.get("visual_emphasis") or "").lower()
    if visual_emphasis in {"figure", "image", "visual"} or visual_count > 1:
        image_requirement = "dominant"
    elif visuals or visual_count == 1:
        image_requirement = "supporting"
    else:
        image_requirement = "none"
    title_characters = sum(
        len(str(atom.get("text") or ""))
        for atom in atoms
        if atom.get("role") == "TITLE"
    )
    deck_characters = sum(
        len(str(atom.get("text") or ""))
        for atom in atoms
        if atom.get("role") == "THESIS"
    )
    callout_characters = sum(
        len(str(atom.get("text") or ""))
        for atom in atoms
        if atom.get("role") in {"KEY_FACT", "PRIMARY_WARNING", "SUPPORTING_FACT"}
    )
    source_characters = sum(
        len(str(atom.get("text") or "")) for atom in sources
    )
    return {
        "schema": "clearvis_atom_content_signature_v1",
        "atom_count": len(atoms),
        "action_count": len(actions),
        "critical_atom_count": len(critical),
        "supporting_fact_count": len(supporting),
        "statistic_count": len(statistics),
        "source_count": len(sources),
        "visual_atom_count": len(visuals),
        "total_characters": total_characters,
        "total_text_characters": total_characters,
        "critical_characters": critical_characters,
        "average_action_length": (
            round(sum(action_lengths) / len(action_lengths), 3)
            if action_lengths
            else 0.0
        ),
        "maximum_atom_length": max(
            (len(str(atom.get("text") or "")) for atom in text_atoms),
            default=0,
        ),
        "required_hierarchy_levels": hierarchy_levels,
        "estimated_hierarchy_levels": hierarchy_levels,
        "preferred_repeated_regions": len(actions),
        "image_requirement": image_requirement,
        "requires_image": image_requirement != "none",
        "title_characters": title_characters,
        "deck_characters": deck_characters,
        "callout_characters": callout_characters,
        "action_total_characters": sum(action_lengths),
        "source_characters": source_characters,
        "has_statistics": bool(statistics),
        "story_block_count": len(atoms),
        "required_story_block_count": sum(bool(atom.get("required")) for atom in atoms),
        "story_role_count": len(roles),
        "atoms_sha256": atoms_payload.get("atoms_sha256"),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step2-json", type=Path, required=True)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--stdout", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    payload = build_content_atoms(load_json(args.step2_json))
    write_json(args.output_json, payload)
    if args.stdout:
        print(json.dumps(payload, ensure_ascii=True, indent=2))
    else:
        print(f"Content atoms: {payload['status']} ({payload.get('atom_count', 0)})")
        print(f"Output {args.output_json}")
    return 0 if payload.get("status") == "atoms_ready" else 2


if __name__ == "__main__":
    raise SystemExit(main())
