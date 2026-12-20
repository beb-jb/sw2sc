# Development verification, 2026-12-19

The latest public-fixture Python suite passed 299 pytest cases with eight skipped.
Unittest ran 248 cases with eight skipped.
The release Rust suite passed 155 tests. The rebuilt WASM package passed all eight
host cases. Each produced an editable tree and passed the metric and shape checks
against its reference. Seven passed two-way difference checks. One used exact face
comparison after one boolean difference was unavailable. The public sketch audit
retained 637 of 796 dimensions.

The earlier reader comparison agreed across 219 inputs. Seven decoded designs differed
in STEP entity sequences; the structure comparison excludes STEP text. Full geometry
equivalence of those differing STEP payloads remains open.

## SolidCraft verification CLI

Use the current stable SolidCraft release for rebuild measurements. Fetch its official GitHub
tag in the source checkout and use the corresponding official release CLI archive when available.
Verify the archive against the release checksums before extracting it. Keep the executable and
its accompanying files together. Set `SOLIDCRAFT_CLI` to the executable and `SOLIDCRAFT_SRC` to
the matching checkout when the defaults do not apply.

For a portable release, record `version`, `tag`, `commit`, `release_url` and `cli_sha256` in
`solidcraft-cli.release.json` next to the executable. The verifier checks the executable hash,
the checkout's clean state and the release tag's commit. It reports unverified installed copies
as stale. Portable releases under `SOLIDCRAFT_RELEASES` are also discovered automatically when
they use the `VERSION/extracted/solidcraft-cli-*/` directory structure. Record the CLI version
and checkout commit with each measurement.

Unset `SOLIDCRAFT_SRC` when running tests that create temporary checkouts so those tests can
discover their own checkout. Set it for rebuild measurements against the verified release.

A native rebuild now passes the geometry gate after the
search tries the recorded non-origin hole placements. The candidate's volume and
area are within 0.1% of the reference, and both geometric differences pass the
same tolerance. The reader retains the earlier placement candidates.

The PR 17 integration passed 364 pytest cases with 29 skipped, 264 unittest cases with
29 skipped, and 194 release Rust tests. The release WASM built and nine host cases
passed. The paired 22-part regression retained 16 matches with zero losses. Across
393 public inputs, the feature comparison found 27 differences and 30 shared
rejections. The design comparison found 67 differences and 30 shared rejections.
STEP entity-sequence agreement alone does not establish geometric equivalence.
See the [working log](development-status.md) for the scope and remaining checks.

The NIST table below records an earlier full run. Its counts are historical until
the full set has been rerun with the current changes.

## What's new on dev since 0.17.3

- **More of the feature tree converts:** Draft, Move Face, Rib, Revolve, Body Move/Copy (translation) and Split (as Split Body).
- **SolidWorks 2012 files:** their feature trees now read (all five NIST CTC 2012 saves), including the 2012 parameter layout for Hole Wizard holes, fillets and chamfers.
- **Parallel checks:** `feature_check.py` and `rebuild_triage.py` now use `--jobs` (default 20), with regression tests for ordered, process-safe reports. Triage's default per-part budget is 300 seconds.
- **Kernel check:** the full NIST set was rerun on SolidCraft CLI 0.50.0. The wider fillet/chamfer reader subsequently moved two more parts from reader-blocked to rebuild attempts: 12 mismatches and 7 reader blockers, still 0 exact matches.
- **Sketches:** more sketch planes found (in our 4,000-part test set, 55 of 93 parts that had a sketch with no plane now have every plane, up from 8); curves and arc centres read from the sketch's curve records; sketches in pre-2010 files read.
- **Holes and chamfers:** Hole Wizard placement sketches recovered; hole placement planes taken from the hole itself; chamfers on hole rims.
- **Patterns:** linear patterns with a consecutive `FIX_n` spacing/count pair now read in Python and Rust, fully decoding two more public parts.
- **Mid-plane extrudes:** `moEndSpec_c` type 6 now becomes a symmetric total-distance extrude directly from the file, rather than a three-way direction search.
- **Straight curve patterns:** uniformly spaced patterns with a unique referenced one-line path now convert as linear patterns in Python and Rust. Two more parts are fully decoded, but both currently time out without a build, so they add no exact matches.
- **Fillet reliability:** only the file-selected edges are blended, without implicit tangent propagation. PartT8 matches again in Python and Rust, restoring the regression baseline to 21 of 22 with zero losses.
- **Large imported parts (issue #1):** STEP output about 14% smaller.
- **Credit:** parts of the rib, hole and sketch readers are ported from [cadkit-kernel](https://github.com/civilkit/cadkit-kernel) (MIT OR Apache-2.0, clean-room); see `THIRD_PARTY_NOTICES.md`.

Full detail: `CHANGELOG.md` **0.18.0** and `logs/working-log.md` on the dev branch.

## NIST test set: where each part is up to

A part counts as **converted** only when its editable feature tree rebuilds in SolidCraft and
matches the part's own solid (volume, area and bounding box within 0.1%, followed by geometric
evidence). Native checks use two-way boolean differences; the read-only host compares exact face
surfaces, areas and centres. Expected sketch dimensions must also reach the delivered model; report
geometric matches and dimension retention separately. An imported-solid fallback is not counted as
conversion success.

Earlier full eight-job run: **0 of 19 converted; 12 of 19 fully decoded and attempted a rebuild;
7 of 19 still blocked by unread features or sketches.** Before this batch those figures were 0,
4 and 15 respectively.

| Part | Saved in | Tree | Current blocker |
|---|---|---|---|
| CTC 01 | SW 2012 | rebuilds, no match | no build to compare |
| CTC 02 | SW 2012 | partly read | a 3D sketch |
| CTC 03 | SW 2012 | rebuilds, no match | no build to compare |
| CTC 04 | SW 2012 | rebuilds, no match | no build to compare |
| CTC 05 | SW 2012 | rebuilds, no match | no build to compare |
| CTC 01 | SW 2018 | rebuilds, no match | 0.6% too much material in the latest run (a loop is an island, or a cut did not take) |
| CTC 02 | SW 2018 | partly read | a 3D sketch |
| CTC 03 | SW 2018 | rebuilds, no match | no build to compare |
| CTC 04 | SW 2018 | rebuilds, no match | no build to compare |
| CTC 05 | SW 2018 | rebuilds, no match | no build to compare |
| FTC 06 | SW 2015 | rebuilds, no match | no build to compare |
| FTC 06 | SW 2018 | rebuilds, no match | no build to compare |
| FTC 07 | SW 2018 | partly read | variable-radius fillets; sketch text |
| FTC 08 | SW 2015 | rebuilds, no match | no build to compare |
| FTC 08 | SW 2018 | rebuilds, no match | no build to compare |
| FTC 09 | SW 2015 | partly read | sketch text only |
| FTC 09 | SW 2018 | partly read | sketch text only |
| FTC 10 | SW 2018 | partly read | a 3D sketch only |
| FTC 11 | SW 2018 | partly read | sketch text only |

Sketch text can't match exactly, because SolidWorks keeps the words but not the letter shapes.

## Full GrabCAD structural batch

All 356 parts in the example folder were checked with 12 workers and a 2 GiB per-process watchdog.
**29 exact feature-tree rebuilds (8.1%)**, 30 built without a match, 113 no-builds, 58 TBD,
117 without feature history, 8 unnumbered streams, no crashes and 1 error (a saved partition with no
`BODY` node). No process hit the memory limit. This is up from 26 exact matches (7.3%): three former
crash cases now rebuild exactly, no previous match was lost, and all 12 crashes are cleared.

The first combined pass used an outer 300-second process timeout, equal to the internal search budget,
so 98 parts could not return a final report. Retrying only those with a 600-second outer limit produced
82 no-builds and 16 built mismatches; the merged 356-part counts above are complete. The completed
JSONL is the next regression baseline.

## Additional private structural sample

A separate rotating 40-part batch from a private model folder was run locally on SolidCraft 0.50.0.
Only aggregate results are published: **6 exact feature-tree rebuilds (15%)**, 5 built without a
match, 10 no-builds, 6 TBD, 12 without feature history and 1 missing-geometry error. No match was
lost; there were no crashes or memory-limit events. The per-part report, filenames, paths and
geometry remain private. The full private scan is stopped and is not used as verification; focused
regression samples run without waiting for it.
