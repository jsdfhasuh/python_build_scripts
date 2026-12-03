"""Verify pinned Release and candidate against both shipped and target update selectors."""
import argparse
import hashlib
import importlib.util
import json
import re
import sys
import zipfile
from pathlib import Path

def require(ok, message):
    if not ok:
        raise ValueError(message)


def exact(root, filename):
    matches = list(root.rglob(filename))
    require(len(matches) == 1 and matches[0].is_file(), f"Expected one {filename} in {root}")
    return matches[0]


def read(path, expected=None):
    raw = path.read_bytes()
    if expected:
        require(hashlib.sha256(raw).hexdigest() == expected, f"SHA256 mismatch: {path}")
    return json.loads(raw)


def load(build, index_path, manifests, contract, updater, *, version, expected, tag, reviewed_index=None):
    index = read(index_path, reviewed_index)
    index_sha = hashlib.sha256(index_path.read_bytes()).hexdigest()
    core = build["core"]
    require(build["status"] == "BUILT" and build["published"] is False, "Candidate provenance missing")
    require(build["source"]["commit"] == expected["app_sha"] and build["packager"]["commit"] == expected["packager_sha"]
            and core["build"] == expected and index["build"] == expected
            and core["version"] == version, "Build identity mismatch")
    require(core["dependency_lock_sha256"] == index["dependency_lock_sha256"], "Lock mismatch")
    require(contract.manifest_digest(core) == build["core_sha256"] == index["core"]["manifest_sha256"],
            "Core manifest digest mismatch")
    require(build["module_index"]["sha256"] == index_sha, "Index is not bound to build")
    contract.validate_core(core)
    updater.validate_module_index(index, {"tag_name": tag, "prerelease": "-preview." in tag})
    indexed = {x["module_id"]: x for x in index["modules"]}
    archives = {x["module_id"]: x for x in build["module_archives"]}
    require(len(index["modules"]) == len(build["module_archives"]) == len(manifests) == 11
            and set(indexed) == set(archives) == set(manifests) == set(core["catalog"]),
            "Module catalog mismatch")
    for name, manifest in manifests.items():
        entry = indexed[name]
        require(entry["build"] == expected and entry["version"] == version, f"Core routing identity mismatch: {name}")
        module_identity = entry.get("module_identity", {"build": entry["build"], "version": entry["version"]})
        require(manifest["module_id"] == name and module_identity == {
            "build": manifest["build"], "version": manifest["version"]
        }, f"Module identity mismatch: {name}")
        require(contract.manifest_digest(manifest) == indexed[name]["manifest_sha256"]
                == archives[name]["manifest_sha256"], f"Manifest digest mismatch: {name}")
        require(indexed[name]["archive"]["sha256"] == archives[name]["sha256"]
                and indexed[name]["archive"]["bytes"] == archives[name]["bytes"],
                f"Archive identity mismatch: {name}")
    contract.validate_module_set(core, manifests)
    return core, index, manifests


def main():
    parser = argparse.ArgumentParser()
    for arg in ("baseline", "candidate", "candidate-app", "baseline-app", "request", "output"):
        parser.add_argument("--" + arg, required=True, type=Path)
    parser.add_argument("--baseline-index", type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.candidate_app.resolve()))
    import module_contract as contract
    import modular_update as updater

    old_spec = importlib.util.spec_from_file_location("baseline_modular_update", args.baseline_app / "modular_update.py")
    old_updater = importlib.util.module_from_spec(old_spec)
    sys.modules[old_spec.name] = old_updater
    old_spec.loader.exec_module(old_updater)

    request = read(args.request)
    target = (request["candidate_run_id"], request["app_sha"], request["candidate_builder_sha"],
              request["core_version"], None, None)
    attempt = request["candidate_run_attempt"]
    require(all(type(x) is int and x > 0 for x in (target[0], attempt)) and
            all(re.fullmatch(r"[0-9a-f]{40}", sha) for sha in target[1:3]), "Invalid pinned candidate")
    report = {"status": "FAIL", "scope": "Pinned Release manifest comparison; not desktop online execution",
              "candidate_run": target[0], "candidate_attempt": attempt, "app_sha": target[1], "builder_sha": target[2], "modules": []}
    try:
        pin = request["reuse_baseline"]
        receipt = read(args.baseline / "release-source.json")
        require(set(pin) in ({"release_tag", "index_sha256"}, {"release_tag", "release_id", "index_sha256"})
                and receipt.get("tag") == pin["release_tag"] and receipt.get("index_sha256") == pin["index_sha256"]
                and type(receipt.get("release_id")) is int and receipt["release_id"] > 0
                and receipt["release_id"] == pin.get("release_id", receipt["release_id"]),
                "Release source does not match reviewed request")
        old_idx_path = args.baseline_index or args.baseline / "source-module-index.json"
        old_idx = read(old_idx_path, pin["index_sha256"])
        old_build = read(args.baseline / "source-build-summary.json")
        old_manifests = {}
        for item in old_idx["modules"]:
            desc = item["archive"]
            require(Path(desc["name"]).name == desc["name"], "Invalid archive filename")
            path = args.baseline / "modules" / desc["name"]
            with zipfile.ZipFile(path) as archive:
                info = archive.getinfo("module.json")
                require(info.file_size <= 32*1024*1024 and archive.namelist().count("module.json") == 1,
                        "Invalid module manifest member")
                old_manifests[item["module_id"]] = json.loads(archive.read(info))
        old_core, old_index, old = load(old_build, old_idx_path, old_manifests, contract, old_updater,
            version=old_idx["core"]["version"], expected=old_idx["build"], tag=pin["release_tag"], reviewed_index=pin["index_sha256"])
        build_dir = args.candidate / f"visionworkshop-modular-evidence-{target[0]}-{attempt}"
        idx_dir = args.candidate / f"visionworkshop-module-index-{target[0]}-{attempt}"
        new_build = read(exact(build_dir, "modular-build-summary.json"))
        new_core, new_index, new = load(new_build, exact(idx_dir, "module-index.json"), read(exact(build_dir, "module-manifests.json")),
            contract, updater, version=target[3], expected={"app_sha":target[1],"packager_sha":target[2],"build_id":request["build_id"]},
            tag=request["tag_name"])
        report["baseline_release"] = {k: receipt[k] for k in ("release_id", "tag", "index_sha256")}
        report["target_index_sha256"] = new_build["module_index"]["sha256"]
        require(new_core["dependency_lock_sha256"] == old_core["dependency_lock_sha256"],
                "Dependency lock changed: online Core update is incompatible; full install migration required")
        require(new_core["core_update_launcher_sha256"] == old_core["core_update_launcher_sha256"],
                "Native launcher changed: dedicated bootstrap migration required")
        require(old_core["catalog"] == new_core["catalog"] and old_core["python"] == new_core["python"],
                "Core catalog or ABI changed")
        old_updater.validate_module_index(new_index, {"tag_name": request["tag_name"], "prerelease": True})
        report["old_updater_accepts_new_index"] = True
        contract.validate_module_set(new_core, old)
        report["old_modules_compatible_with_new_core"] = True
        report["dependency_lock_sha256"] = new_core["dependency_lock_sha256"]
        report["core_update_launcher_sha256"] = new_core["core_update_launcher_sha256"]
        entries = {x["module_id"]: x for x in new_index["modules"]}
        baseline_entries = {x["module_id"]: x for x in old_index["modules"]}
        installed, contents = {}, {}
        for name in sorted(old):
            a, b = old[name], new[name]
            if contract.module_content_digest(a) == contract.module_content_digest(b):
                require(a == b and baseline_entries[name]["archive"] == entries[name]["archive"],
                        f"Original unchanged manifest/ZIP not preserved: {name}")
            installed[name] = contract.manifest_digest(a)
            contents[name] = contract.module_content_digest(a)
            new_digest = contract.module_content_digest(b)
            require(new_digest == entries[name]["content_sha256"], f"Target content digest mismatch: {name}")
            changed_fields = sorted(k for k in set(a) | set(b)
                                    if k not in {"version", "build", "core_versions"} and a.get(k) != b.get(k))
            af = {x["path"]: x for x in a["files"]}
            bf = {x["path"]: x for x in b["files"]}
            differences = sorted(k for k in set(af) | set(bf) if af.get(k) != bf.get(k))
            report["modules"].append({"module_id": name, "old_manifest_sha256": installed[name],
                "new_manifest_sha256": entries[name]["manifest_sha256"],
                "old_content_sha256": contents[name], "new_content_sha256": new_digest,
                "same_content": contents[name] == new_digest, "changed_fields": changed_fields,
                "changed_file_count": len(differences), "changed_files": differences[:100],
                "archive_bytes": entries[name]["archive"]["bytes"]})
        changed = {row["module_id"] for row in report["modules"] if not row["same_content"]}
        names = sorted(old)
        checked = 0
        for mask in range(1 << len(names)):
            subset = {name for i, name in enumerate(names) if mask & (1 << i)}
            if any(not set(old[name]["requires"]) <= subset for name in subset):
                continue
            # Independently compute expected changed installed roots plus their missing target dependencies.
            expected = set(changed & subset)
            queue = list(expected)
            while queue:
                for dep in new[queue.pop()]["requires"]:
                    if dep not in expected and (dep not in subset or dep in changed):
                        expected.add(dep)
                        queue.append(dep)
            old_plan = old_updater._required_module_updates(new_index, {n: installed[n] for n in subset})
            required = updater._required_module_updates(new_index,
                {n: installed[n] for n in subset}, {n: contents[n] for n in subset})
            require(set(required) == set(old_plan) == expected,
                    f"Unexpected selected modules for {sorted(subset)}: {required} / {old_plan}")
            checked += 1
        report["dependency_closed_install_sets_checked"] = checked
        report["old_and_new_clients_select_no_module_archives"] = not changed
        report["changed_modules"] = sorted(changed)
        report["required_module_download_count"] = len(changed)
        report["selection_verified"] = True
        report["required_module_download_bytes"] = sum(entries[n]["archive"]["bytes"] for n in changed)
        report["core_download_bytes"] = new_index["core"]["archive"]["bytes"]
        report["status"] = "PASS"
    except Exception as error:
        report["error"] = str(error)
    finally:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
