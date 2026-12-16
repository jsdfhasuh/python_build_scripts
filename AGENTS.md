# Repository Agent Guide

## Scope
This repository maintains the PyInstaller build helper (`build.py`), target JSON configs,
and GitHub Actions workflows for external source repositories.
Do not modify the application code that is referenced by target configs.

## Build / Lint / Test Commands
Tests use standard-library unittest; no separate lint framework is configured.
Unit tests use Pillow, PyYAML and zstandard==0.25.0, without Torch or Qt. Windows fixture acceptance also uses
PyInstaller and pefile in a separate test environment.

### Build
- VisionWorkshop: python scripts/release_wizard_emo_vision_train.py (local P5 build and validation).
- Guided CLI: python scripts/build_vision_train_modular.py build-sbs --help
- Local only: python scripts/release_wizard_emo_vision_train.py validate --candidate <path>
- Other products: python build.py --config <target.json> [--dry-run | --clean] [--specpath <dir>]
- Emo Master artifacts: `.\scripts\publish-local-release.ps1 -Target emo-master -ReleaseTag v0.6.0 -SourceRoot <emo_master> -BuildOnly -OutputDirectory <dir>`
- Emo Master wizard: `python scripts\release_wizard_emo_master.py`

For other products set SOURCE_ROOT to the corresponding checkout and supply its explicit config.

### Single Test
- Full unit/CLI suite: `python -m unittest discover -s tests -v`
- Default-target baseline: `python -m unittest discover -s tests -p test_build_baseline.py -v`
- Tests use fixtures and mocked compilers, not real Windows EXEs or a production Release.
- Minimal validation:
  - `python -m py_compile build.py`
  - verify the affected P5 contracts and Windows offline downloader tests
  - python build.py --config configs/emo-master.json --dry-run with SOURCE_ROOT set when applicable

## Configuration
`configs/*.json` fields used by `build.py`:
- `source_repo`: external source repository in `owner/repo` form
- `release_repo`: optional default GitHub Release repository in `owner/repo` form
- `python_version`: Python version used by GitHub Actions
- `pyinstaller_version`: optional pinned PyInstaller version metadata
- `release_asset_name`: GitHub Release asset name template
- `source_version_file`: optional source file used to validate release tag against `__version__`
- `ci_extra_packages`: extra packages installed by GitHub Actions after source requirements
- `entry`: path to entry script, usually using `${SOURCE_ROOT}`
- `name`: output name
- `onefile`: true/false, onefile or onedir
- `console`: true/false, console window
- `collect_conda_runtime_dlls`: collect the full Conda runtime DLL set; defaults to true
- `icon`: icon path or null
- `add_data`: list of data mappings
- `hidden_imports`: list of hidden imports
- `excludes`: list of excluded modules
- `collect_binaries`: list of modules to collect binaries from
- `extra_args`: raw PyInstaller args
- `installer`: optional Inno Setup configuration and installer smoke-test settings

## VisionWorkshop P5 only
- Read docs/p5-build.md and docs/p5-publication.md. The dedicated wizard defaults to a local
  build-sbs, not a full ZIP. Confirm the two exact clean Git revisions, CPython and dependency
  locks, prepared assets, CRT and actual UTF-8 release notes. Validate the original candidate
  with its full reports, media and layout. A local run never grants permission to publish.
- Preserve the P5 root, entry, ABI, module provenance, ordered parts, size, checksum and receipt
  checks. The old full ZIP and its size are not P5 gates. Never remove an older referenced asset.
- Stable only via visionworkshop-p5-stable.yml: stage, independent review of the sealed receipt,
  publish-reviewed. No direct Stable publish, no edits to an existing release and no fallback
  to generic Windows builds. Keep diagnostic fixtures separate from product acceptance.
- Keep other products on their explicit config and original guarded release path. Do not reuse
  a retired target's local defaults. Cross-repository callers must supply the packager ref.
- A fresh install or legacy migration uses a new directory. Preserve online updates, offline
  imports, repair and rollback. Never claim real installation or hardware checks from fixtures.
- Run targeted P5 build/validation, delivery, preflight and wizard checks; run the Windows
  downloader fixtures when changing transfers. Keep the full suite in the existing CI.

## Code Style
Follow these rules when editing Python in this repository.

### Formatting
- Indentation: 2 spaces
- Line length: prefer <= 100 chars
- Use single quotes for strings unless clarity requires double quotes

### Imports
- Standard library first, third-party next, local last
- One import per line when possible
- Avoid wildcard imports

### Types
- Avoid `Any`
- Prefer explicit types for public functions
- Keep type hints simple and readable

### Naming
- Variables: camelCase
- Functions: verb-led names (e.g., `getConfig`, `loadConfig`)
- Constants: UPPER_SNAKE_CASE

### Error Handling
- Fail fast with actionable messages
- Avoid broad `except Exception` unless logging and re-raising
- Do not swallow exceptions silently

### Comments
- Only add comments for non-obvious logic
- Comments must be in English

### Cleanup
- Remove unused code
- Do not comment out dead code; delete it

## Build Script Conventions
- Keep `build.py` behavior deterministic
- Prefer configuration in `configs/*.json` over hardcoding
- Keep PyInstaller arguments explicit and logged

## Cursor / Copilot Rules
- No `.cursor/rules/`, `.cursorrules`, or `.github/copilot-instructions.md` found

## Safety
- Do not modify `build/` or `dist/` by hand
- Do not hardcode machine-specific paths beyond target config files
