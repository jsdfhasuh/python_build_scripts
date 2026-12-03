"""Offline Protocol 4 Stable metadata preparation; deliberately has no publication or latest operation.

Inputs come from a trusted candidate run and separately reviewed physical acceptance evidence.
The approval digest must be provided independently (not copied from an untrusted report).
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from prepare_visionworkshop_modular_release import read_json, require, sha256_file

PHYSICAL = {"t1000_gpu_inference", "physical_power_loss_recovery", "external_anomalydetect_installation"}


def prepare(index_path, summary_path, qualification_path, approved_sha256, output):
    require(re.fullmatch(r"[0-9a-f]{64}", approved_sha256) and sha256_file(qualification_path) == approved_sha256,
            "Qualification file is not the independently reviewed report")
    index, summary, report = map(read_json, (index_path, summary_path, qualification_path))
    build = index["build"]
    version = index["core"]["version"]
    tag = "v" + version
    require(re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version)
            and build["build_id"] == version, "Stable requires a dedicated Stable candidate, not a Preview")
    require(index["protocol_version"] == 4 and index["qualification"]["release"] == "NOT_QUALIFIED"
            and report.get("product") == "VisionWorkshop" and report.get("tag") == tag
            and report.get("build") == build == summary.get("build") and report.get("qualification") == "QUALIFIED"
            and report.get("core_sha256") == index["core"]["manifest_sha256"] == summary.get("core_sha256")
            and report.get("candidate_index_sha256") == sha256_file(index_path) == summary["module_index"].get("sha256")
            and report.get("product_summary_sha256") == sha256_file(summary_path),
            "Qualification does not bind this specific candidate")
    require(summary.get("cpu_product_fixtures") == "PASS" and summary["module_index"].get("status") == "PASS"
            and isinstance(summary.get("cases"), list) and len(summary["cases"]) >= 26
            and len({c["name"] for c in summary["cases"]}) == len(summary["cases"])
            and all(c.get("status") == "PASS" for c in summary["cases"])
            and len(summary.get("core_integrity_checks", [])) == 12
            and all(c.get("status") == "PASS" and all(c.get(k) == [] for k in ("missing", "extra", "changed"))
                    for c in summary["core_integrity_checks"]), "Candidate software gates did not pass")
    checks = report.get("physical_evidence")
    require(isinstance(checks, dict) and set(checks) == PHYSICAL, "Required physical evidence is incomplete")
    for key, check in checks.items():
        file = check.get("file")
        require(isinstance(file, str) and re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9]+", file)
                and check.get("status") == "PASS", f"Missing physical acceptance: {key}")
        path = qualification_path.parent / file
        require(path.is_file() and not path.is_symlink() and path.stat().st_size > 0
                and sha256_file(path) == check.get("sha256"), f"Physical evidence digest mismatch: {key}")
    maxima = {m["core_versions"]["max_exclusive"] for m in index["modules"]}
    require(len(maxima) == 1, "Inconsistent candidate module compatibility ranges")
    index["qualification"]["release"] = "QUALIFIED"
    index["qualification"]["qualification_report_sha256"] = approved_sha256
    # Same canonical byte format as module_contract.canonical_json (including newline).
    raw = (json.dumps(index, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()
    identity = {"schema_version": 1, "product": "VisionWorkshop", "release_tag": tag,
                "release_channel": "stable", "core_version": version, "build_id": build["build_id"],
                "application_commit": build["app_sha"], "builder_commit": build["packager_sha"],
                "release_qualification": "QUALIFIED", "qualification_report_sha256": approved_sha256,
                "max_core_version_exclusive": maxima.pop()}
    output.mkdir(exist_ok=False)
    (output / "module-index.json").write_bytes(raw)
    (output / "visionworkshop-modular-release-identity.json").write_text(json.dumps(identity, indent=2) + "\n", encoding="utf-8")
    return {"status": "METADATA_PREPARED_ONLY", "published": False, "set_latest": False,
            "qualified_module_index_sha256": hashlib.sha256(raw).hexdigest()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("index", "product-summary", "qualification", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--approved-sha256", required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.index, args.product_summary, args.qualification, args.approved_sha256, args.output)))
