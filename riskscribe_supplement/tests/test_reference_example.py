from __future__ import annotations

import hashlib
import json
import struct
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "mobile_land_cover_reference"


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class MobileLandCoverReferenceTests(unittest.TestCase):
    def test_input_records_match_immutable_registry(self) -> None:
        input_payload = load_json(EXAMPLE / "input.json")
        registry = load_json(
            EXAMPLE / "provenance" / "immutable_registry.json"
        )
        self.assertEqual(
            input_payload["retrieval_snapshot"]["records"],
            registry["data_targets"]["land_cover_distribution"]["records"],
        )
        self.assertEqual(
            input_payload["retrieval_snapshot"]["source"],
            registry["data_targets"]["land_cover_distribution"]["source"],
        )

    def test_structured_output_matches_bound_content(self) -> None:
        output = load_json(EXAMPLE / "output_data.json")
        registry = load_json(
            EXAMPLE / "provenance" / "immutable_registry.json"
        )
        bindings = {
            item["block_id"]: item["content_payload"]
            for item in registry["content_bindings"]
        }
        self.assertEqual(
            output["content"]["headline"]["text"],
            bindings["hook_headline"],
        )
        self.assertEqual(
            output["content"]["kpi"]["value"],
            bindings["hook_kpi"]["value"],
        )
        self.assertEqual(
            output["content"]["recommended_actions"],
            bindings["action_guidance"],
        )
        self.assertEqual(
            output["content"]["source_footer"],
            bindings["source_footer"],
        )

    def test_frozen_artifact_hashes(self) -> None:
        output = load_json(EXAMPLE / "output_data.json")
        for relative_path, expected in output["artifact_sha256"].items():
            path = EXAMPLE / relative_path
            self.assertTrue(path.is_file(), relative_path)
            observed = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(observed, expected, relative_path)

    def test_reference_png_dimensions(self) -> None:
        data = (EXAMPLE / "infographic.png").read_bytes()[:24]
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual((width, height), (1200, 675))

    def test_background_received_no_immutable_values(self) -> None:
        contract = load_json(
            EXAMPLE
            / "provenance"
            / "background_generation_contract.json"
        )
        self.assertEqual(contract["status"], "generated")
        self.assertFalse(contract["retrieved_records_received"])
        self.assertFalse(contract["content_payloads_received"])
        self.assertFalse(contract["immutable_values_received"])
        self.assertFalse(contract["chart_or_map_replacement_authority"])


if __name__ == "__main__":
    unittest.main()
