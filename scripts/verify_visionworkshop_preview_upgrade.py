"""One-time read-only gate for the reviewed 1.0.42 -> 1.0.43 Preview."""
import argparse
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

LOCK = "0c44c15e55175c05c19e81d9a4e0f9db93f1a210927a197325221bcd1c09cacf"
LAUNCHER = "324073e413b7e26e1f9fc4adc497e6f7fa04dc0200dfdeb54f22437e828f6c4d"
BASE = (46133440850, "59230ee4e6fb68557a6fdb382826568b5d541fec", "403d4b5ff0e2e0965a48824f7e5c25946fd18a4f",
        "1.0.42", "bdb1e057a2a6ebc26191affa3be806f921474b6f30357fe9a9a592d17a26288a",
        "e6aa54a8d8b61d4dec101d9a0d33daf604364883e8f7bfb9911f75a9cb35c62a")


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


def load(root, identity, contract, updater, *, attempt=1, reused=False):
    run, app, builder, version, build_sha, index_sha = identity
    build_dir = root / f"visionworkshop-modular-evidence-{run}-{attempt}"
    index_dir = root / f"visionworkshop-module-index-{run}-{attempt}"
    build = read(exact(build_dir, "modular-build-summary.json"), build_sha)
    index_path = exact(index_dir, "module-index.json")
    index = read(index_path, index_sha)
    index_sha = hashlib.sha256(index_path.read_bytes()).hexdigest()
    manifests = read(exact(build_dir, "module-manifests.json"))
    expected = {"app_sha": app, "packager_sha": builder, "build_id": version + "+preview1"}
    core = build["core"]
    require(build["status"] == "BUILT" and build["published"] is False
            and build["module_reuse"]["enabled"] is reused, "Unpublished build or reuse binding mismatch")
    require(build["source"]["commit"] == app and build["packager"]["commit"] == builder
            and core["build"] == expected and index["build"] == expected
            and core["version"] == version, "Build identity mismatch")
    require(core["dependency_lock_sha256"] == LOCK and index["dependency_lock_sha256"] == LOCK
            and core["core_update_launcher_sha256"] == LAUNCHER, "Lock or launcher changed")
    require(contract.manifest_digest(core) == build["core_sha256"] == index["core"]["manifest_sha256"],
            "Core manifest digest mismatch")
    require(build["module_index"]["sha256"] == index_sha, "Index is not bound to build")
    contract.validate_core(core)
    updater.validate_module_index(index, {"tag_name": "v" + version + "-preview.1", "prerelease": True})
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
    require(request["build_id"] == target[3] + "+preview1" and request["tag_name"] == "v" + target[3] + "-preview.1",
            "Wrong Preview request identity")
    report = {"status": "FAIL", "scope": "Original CI manifest comparison, not desktop online execution",
              "baseline_run": BASE[0], "candidate_run": target[0], "candidate_attempt": attempt, "app_sha": target[1], "builder_sha": target[2], "modules": []}
    try:
        old_core, old_index, old = load(args.baseline, BASE, contract, old_updater)
        require(request.get("reuse_baseline") == {"run_id": BASE[0], "run_attempt": 1, "index_sha256": BASE[5]},
                "This Core-only release requires the reviewed 1.0.42 archive baseline")
        new_core, new_index, new = load(args.candidate, target, contract, updater, attempt=attempt, reused=True)
        require(old_core["catalog"] == new_core["catalog"] and old_core["python"] == new_core["python"],
                "Core catalog or ABI changed")
        old_updater.validate_module_index(new_index, {"tag_name": request["tag_name"], "prerelease": True})
        report["old_updater_accepts_new_index"] = True
        contract.validate_module_set(new_core, old)
        report["old_modules_compatible_with_new_core"] = True
        report["dependency_lock_sha256"] = LOCK
        report["core_update_launcher_sha256"] = LAUNCHER
        entries = {x["module_id"]: x for x in new_index["modules"]}
        baseline_entries = {x["module_id"]: x for x in old_index["modules"]}
        installed, contents = {}, {}
        for name in sorted(old):
            a, b = old[name], new[name]
            require(a == b and baseline_entries[name]["archive"] == entries[name]["archive"],
                    f"Original installed manifest/ZIP not preserved: {name}")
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
        require(all(x["same_content"] for x in report["modules"]), "Actual module content changed; do not publish")
        names = sorted(old)
        checked = 0
        for mask in range(1 << len(names)):
            subset = {name for i, name in enumerate(names) if mask & (1 << i)}
            if any(not set(old[name]["requires"]) <= subset for name in subset):
                continue
            require(not old_updater._required_module_updates(new_index, {name: installed[name] for name in subset}),
                    f"1.0.42 client would redownload a module: {sorted(subset)}")
            required = updater._required_module_updates(new_index,
                {name: installed[name] for name in subset}, {name: contents[name] for name in subset})
            require(not required, f"Unexpected module downloads: {sorted(subset)} -> {required}")
            checked += 1
        report["dependency_closed_install_sets_checked"] = checked
        report["old_and_new_clients_select_no_module_archives"] = True
        report["required_module_download_bytes"] = 0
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
