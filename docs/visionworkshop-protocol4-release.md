# VisionWorkshop Protocol 4 release maintenance

## Durable build baseline

Normal candidate, preflight and publication requests bind `reuse_baseline`: the
exact tag, SHA-256 of `module-index.json`, and optional numeric Release ID in
`jsdfhasuh/emo-vision-train-release`. They never query a historical Actions run
to recover an already released baseline. The current candidate Actions evidence
is still checked independently before publication; it is not a rolling archive
for the next version. Do not change an existing published asset in place.

The public v1.0.43-preview.1 baseline is Release 467309862. Its index SHA-256 is
`114a24b03b622a3085db98316be94bb2c92b5b8d34a3e3f6b8d8b2a85c4924ac`.
The build evidence is an ordinary Release asset and contains the installed
distribution inventory, the Windows bootloader source/build receipt, and the
original guarded binary. Independently downloaded Release evidence and the
old Actions evidence both contain the 278,528-byte PE whose SHA-256 is
`57b2568c3743d8dc17d60db786acbcf13fa24f3f64863c5cc6b39e943aafe893`.
The new Release index references the exact 11 old module asset bytes. This
retains the originals without extending Actions retention or re-uploading them
to a second archive. The withdrawn v1.0.42-preview.1 keeps its own Core, original
index and evidence as draft Release 462073510. Read it only with an existing
authorized credential and that exact numeric ID, never republish it. Normal
builds do not need a draft credential.

Select a new candidate with its existing Version/Build ID and the previous
Release's pinned index; no workflow edit is needed for a new version number.
Changing native bootloader inputs (including PyInstaller or the stable launcher)
cannot reuse the old native entry contract. Build for a separate installation
when that contract or the dependency lock changes; do not bypass the old
transaction or pretend the update was in-place.

## Asset scope

A complete published release always serves the Core, complete current module
catalog, and checksums and provenance metadata for offline users. A skipped
module upload in candidate CI is only a transfer optimization: the gate must
materialize the original ZIP from the exact declared Release and verify size,
SHA-256, manifest, dependency lock and ABI. A missing or incorrect rebuilt
artifact cannot be filled silently with an old ZIP.

Measure actual build wall time, candidate module bytes uploaded, Release bytes
downloaded to obtain original inputs, and client downloads separately. The
verified historical Core-only upgrade used 180,546,054 Core bytes and zero
module ZIPs. The aggregate 2,610,790,310 bytes for 11 modules represents the
maximum repeated candidate upload avoided when all match; it is not a savings
claim until measured for the new CI candidate.

## Channel and migration boundary

Preview and Stable retain distinct tag, build, index and Release identity
contracts. Preview product reports do not qualify Stable; actual qualification
is a separate gate and requires independent native product and field evidence,
not a flag that upgrades a report. The publication workflow remains Preview
only until a separately approved Stable publication is warranted. No new
release is authorized by a successful engineering candidate.

Protocol 3's deployed v1.0.41 updater reads GitHub's `/releases/latest`.
Preserve it as Latest while those users remain. A future qualified Protocol 4
stable publication in the same repository must explicitly avoid changing
Latest, check it afterward, and be approved as a distinct operation. Protocol 3
users migrate manually into a new installation directory and keep their old
installation for rollback. The existing Preview and Stable assets are never
replaced for this migration.
