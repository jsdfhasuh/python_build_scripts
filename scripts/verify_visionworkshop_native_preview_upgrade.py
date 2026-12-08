"""Native pinned Release -> candidate transaction with an instrumented offline Release origin.

Runs in the existing Windows candidate job. The origin supplies original candidate
bytes to the shipped providers; network/GitHub distribution is not claimed.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.response import addinfourl

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_records import fileHash
from scripts.verify_vision_train_modular_product import activeIdentity, checkCase, cli, extractCore, productEnvironment

BASE = "https://api.github.com/repos/jsdfhasuh/emo-vision-train-release/releases"
SCOPE = "Actual frozen install, native Windows transaction/restart; updater provider uses read-only local GitHub-response fixture, not network"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def emit(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class Origin:
    """Exercise the stock provider opener/streaming/checksum boundary; no real network."""
    def __init__(self, raw_index, core_zip, module_paths=None):
        index = json.loads(raw_index)
        core = index["core"]
        build = index["build"]
        prefix = core["version"] + "+preview"
        build_id = build["build_id"]
        require(build_id.startswith(prefix) and build_id[len(prefix):].isdigit()
                and not build_id[len(prefix):].startswith("0"), "Invalid Preview build ID")
        tag = "v" + core["version"] + "-preview." + build_id[len(prefix):]
        identity = {"schema_version": 1, "product": "VisionWorkshop", "release_tag": tag,
                    "release_channel": "preview", "core_version": core["version"],
                    "build_id": build["build_id"], "application_commit": build["app_sha"],
                    "builder_commit": build["packager_sha"], "release_qualification": "NOT_QUALIFIED",
                    "max_core_version_exclusive": index["modules"][0]["core_versions"]["max_exclusive"]}
        metadata = {"module-index.json": raw_index,
                    "visionworkshop-modular-release-identity.json": json.dumps(identity).encode()}
        archives = [core["archive"], *(m["archive"] for m in index["modules"])]
        sums = [(x["sha256"], x["name"]) for x in archives]
        sums += [(hashlib.sha256(v).hexdigest(), k) for k, v in metadata.items()]
        metadata["SHA256SUMS.txt"] = "".join(f"{sha}  {name}\n" for sha, name in sums).encode()
        assets = []
        self.objects = {}
        self.requests = []
        self.core_zip = core_zip
        for data, size, name, sha in [
            *((v, len(v), k, hashlib.sha256(v).hexdigest()) for k, v in metadata.items()),
            *((core_zip if x is archives[0] else (module_paths or {}).get(x["name"]), x["bytes"], x["name"], x["sha256"]) for x in archives)
        ]:
            asset_id = len(assets) + 1
            assets.append({"id": asset_id, "name": name, "size": size, "digest": "sha256:" + sha})
            self.objects[f"{BASE}/assets/{asset_id}"] = (name, data)
        self.objects[BASE + "?per_page=100&page=1"] = ("releases", json.dumps([{
            "id": 1, "tag_name": tag, "draft": False, "prerelease": True, "assets": assets
        }]).encode())

    def open(self, request, *, timeout):
        name, obj = self.objects[request.full_url]
        self.requests.append(name)
        require(obj is not None, f"Unexpected module archive request: {name}")
        size = obj.stat().st_size if isinstance(obj, Path) else len(obj)
        stream = obj.open("rb") if isinstance(obj, Path) else io.BytesIO(obj)
        return addinfourl(stream, {"Content-Length": str(size)}, request.full_url, 200)


def probe(args):
    # Separate processes mean the baseline and upgraded provider AND module contract are
    # loaded from the installed Core, not from an already-imported candidate module.
    sys.path.insert(0, str(args.install / "python"))
    import modular_update
    core = read(args.install / "core.json")
    status = read(args.snapshot)["result"]
    targets = read(args.module_targets)
    paths = {item["name"]: Path(item["path"]) for item in targets}
    origin = Origin(args.index.read_bytes(), args.core_zip, paths)
    provider = modular_update.ModularReleaseProvider(opener=origin.open)
    info = provider.discover(core, status)
    if args.before:
        require(info and info.kind == "core" and not info.module_archives, "Expected a Core-only plan")
        descriptor = info.core_archive
        downloaded = provider.download_file(info.assets[descriptor["name"]], descriptor,
                                            args.cache / descriptor["name"])
        require(fileHash(downloaded) == descriptor["sha256"], "Core download SHA mismatch")
        require([n for n in origin.requests if n.endswith(".zip")] == [descriptor["name"]],
                "Expected exactly one Core archive request")
    elif args.modules:
        require(info and info.kind == "modules" and set(info.changed_modules) == {item["module_id"] for item in targets},
                "Changed module selection differs from pinned content comparison")
        for desc in info.module_archives:
            require(desc["name"] in paths, "Unchanged module requested")
            dest = provider.download_file(info.assets[desc["name"]], desc, args.cache / desc["name"])
            require(fileHash(dest) == desc["sha256"], "Changed module hash mismatch")
            entry = next(m for m in info.index["modules"] if m["archive"]["name"] == desc["name"])
            modular_update._verify_module_archive_identity(dest, entry)
        require(sorted(n for n in origin.requests if n.endswith(".zip")) == sorted(paths),
                "Unexpected changed-module requests")
    else:
        require(info is None and not any(n.endswith(".zip") for n in origin.requests),
                "Upgraded client still selects or requests archive bytes")
    emit(args.result, {"requests": origin.requests, "plan": info.kind if info else "none",
                       "provider_sha256": fileHash(Path(modular_update.__file__))})


def run(args):
    require(os.name == "nt", "Windows hosted product execution required")
    build = read(args.summary)
    index_path = Path(build["module_index"]["path"]).resolve()
    index = read(index_path)
    target_zip = Path(build["core_archive"]["path"]).resolve()
    require(build["module_reuse"]["enabled"] is True and fileHash(index_path) == build["module_index"]["sha256"]
            and fileHash(target_zip) == index["core"]["archive"]["sha256"], "Candidate archive/index mismatch")
    baseline = args.old_core.resolve()
    pin = read(args.reuse / "release-source.json")
    base_index_path = args.baseline_index or args.reuse / "source-module-index.json"
    require(fileHash(base_index_path) == pin["index_sha256"], "Pinned baseline index differs")
    base_index = read(base_index_path)
    old_core = base_index["core"]["manifest_sha256"]
    core_descriptor = base_index["core"]["archive"]
    require(baseline.stat().st_size == core_descriptor["bytes"] and fileHash(baseline) == core_descriptor["sha256"],
            "Wrong published baseline Core ZIP")
    output = args.output.resolve()
    output.mkdir(exist_ok=False)
    reports = output / "reports"
    reports.mkdir()
    (output / "empty-cwd").mkdir()
    report = {"schema_version": 1, "status": "FAIL", "scope": SCOPE, "baseline_core_sha256": old_core,
              "target_core_sha256": build["core_sha256"], "target_build": index["build"]}
    try:
        # Lower bound from the exact archive inventories; not a substitute for
        # the transaction's own space checks. Run before and clean before the normal matrix.
        free = shutil.disk_usage(output).free
        required = (sum(x["archive"]["expanded_bytes"] for x in index["modules"])
                    + 3 * index["core"]["archive"]["expanded_bytes"] + target_zip.stat().st_size)
        report.update(free_before=free, minimum_install_bytes=required)
        require(free >= required, f"Insufficient scratch for original install: {free} < {required}")
        exe = extractCore(baseline, output / "install")
        install = exe.parent
        expected = {m["module_id"]: m["manifest_sha256"] for m in index["modules"]}
        require(fileHash(install / "core.json") == old_core and len(expected) == 11, "Wrong extracted Core/catalog")
        source_summary = read(args.reuse / "source-build-summary.json")
        old_entries = {m["module_id"]: m for m in base_index["modules"]}
        old_expected = {k: m["manifest_sha256"] for k, m in old_entries.items()}
        require(set(old_expected) == set(expected) and
                old_expected == {m["module_id"]: m["manifest_sha256"] for m in source_summary["module_archives"]},
                "Baseline manifests or target catalog mismatch")
        archives = {m["module_id"]: m for m in build["module_archives"]}
        changed = []
        for m in index["modules"]:
            name, before = m["module_id"], old_entries[m["module_id"]]
            if before["manifest_sha256"] == m["manifest_sha256"]:
                continue
            require(before.get("content_sha256") is None or before["content_sha256"] != m.get("content_sha256"),
                    "Repackaged unchanged module should reuse the original")
            changed.append({"module_id": name, "name": m["archive"]["name"], "path": archives[name]["path"]})
        emit(reports / "changed-targets.json", changed)
        originals = list((args.reuse / "modules").resolve().glob("*.zip"))
        require(len(originals) == 11, "Need all original offline module archives")
        env = productEnvironment(output)
        cli(exe, ["install", *map(str, originals)], reports, "baseline-install", env, timeout=1800)
        active, _ = cli(exe, ["activate"], reports, "baseline-active", env, timeout=1200)
        require(activeIdentity(active, old_core)["modules"] == old_expected, "Baseline registry differs")
        cache = output / "download"
        def discover(snapshot, label, before=False, modules=False):
            dest = reports / (label + ".json")
            subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "probe",
                            "--install", str(install), "--index", str(index_path),
                            "--snapshot", str(reports / (snapshot + ".json")), "--core-zip", str(target_zip),
                            "--cache", str(cache), "--result", str(dest), "--module-targets", str(reports / "changed-targets.json"),
                            *(["--before"] if before else []), *(["--modules"] if modules else [])],
                           check=True, timeout=480, env=env)
            return read(dest)
        before = discover("baseline-active", "before", before=True)
        archive = index["core"]["archive"]
        launcher = install / "VisionWorkshopLauncher.exe"
        subprocess.run([str(launcher), "--upgrade-core", str(cache / archive["name"]), archive["sha256"]],
                       cwd=output / "empty-cwd", env=env, check=True, timeout=2400)
        require(fileHash(install / "core.json") == build["core_sha256"] != old_core, "Upgrade did not commit target Core")
        module_requests = 0
        if changed:
            cli(launcher, ["status"], reports, "pre-modules", env, timeout=600)
            selection = discover("pre-modules", "install-changed", modules=True)
            module_requests = sum(n.endswith(".zip") for n in selection["requests"])
            installed, _ = cli(launcher, ["install", *(str(cache / m["name"]) for m in changed)], reports, "install-changed-cli", env, timeout=1800)
            require(installed["result"].get("pending") is True, "Changed modules did not form a pending transaction")
            cli(launcher, ["activate"], reports, "activate-changed", env, timeout=1200)
        snapshots = []
        for i in (1, 2):
            label = f"restarted-status-{i}"
            status, _ = cli(launcher, ["status"], reports, label, env, timeout=600)
            identity = activeIdentity(status, build["core_sha256"])
            require(identity["modules"] == expected and not status["result"].get("pending")
                    and not any(m.get("status") == "broken" for m in status["result"]["modules"]),
                    "Restart did not retain the original active module manifests")
            snapshots.append(discover(label, f"after-{i}"))
        checkCase(exe, "ort", reports, "restarted-native-ort", env, build["core"], identity, timeout=300)
        report.update(status="PASS", module_count=len(expected), post_restart_checks=len(snapshots),
                      core_download_bytes=archive["bytes"], module_archive_requests=module_requests,
                      changed_modules=sorted(m["module_id"] for m in changed),
                      registry_manifest_digests=expected, initial_provider=before, restarted_providers=snapshots)
    except Exception as error:
        report["error"] = str(error)
        control = output / "install" / "VisionWorkshop" / ".core-update"
        diagnostic = control / "last-upgrade.json"
        if diagnostic.is_file() and diagnostic.stat().st_size <= 65536:
            shutil.copyfile(diagnostic, reports / "last-upgrade.json")
        raise
    finally:
        emit(reports / "native-preview-upgrade.json", report)
    # Release scratch before the independent full native matrix. Preserve all reports.
    for scratch in ("install", "download", "isolated-user", "isolated-temp"):
        if (output / scratch).is_dir():
            shutil.rmtree(output / scratch)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="mode", required=True)
    for mode, paths in [("run", ("summary", "old-core", "reuse", "output")),
                        ("probe", ("install", "index", "snapshot", "core-zip", "cache", "result", "module-targets"))]:
        sub = subs.add_parser(mode)
        for path in paths:
            sub.add_argument("--" + path, type=Path, required=True)
        if mode == "run":
            sub.add_argument("--baseline-index", type=Path)
        if mode == "probe":
            sub.add_argument("--modules", action="store_true")
            sub.add_argument("--before", action="store_true")
    args = parser.parse_args()
    (run if args.mode == "run" else probe)(args)
