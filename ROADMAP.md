# Roadmap

sw2sc reads SolidWorks files without SolidWorks and rebuilds their **editable feature structure**
in SolidCraft. Success is a feature-tree rebuild whose volume, surface area and bounding box match
the saved solid within 0.1%, followed by geometric evidence (two-way differences natively, or exact
face geometry in the read-only host). Expected sketch dimensions must also survive into the delivered
model. An imported STEP solid is only a fallback and does **not** count; a geometric match with missing
dimensions is not a complete conversion. Report geometry and dimension retention separately.

This file is for choosing and allocating work. `ISSUES.md` holds diagnoses, `docs/clean-room.md`
holds format evidence, and [the working log](docs/development-status.md) holds shareable attempts
and measurements. Keep detailed local records in `logs/working-log.md` when available. Current
benchmark tables belong in `docs/dev-build.md`, not in this allocation queue.

Read `CONTRIBUTING.md` before starting: clean-room sources, privacy, Python/Rust parity, and the
required checks.

## Completed and verified scopes

| Work | Result |
|---|---|
| [Issue #5](https://github.com/bobthecooldad/sw2sc/issues/5) | Point, plane and offset end references rebuild in the checked point, plane and offset layouts. |
| [Issue #6](https://github.com/bobthecooldad/sw2sc/issues/6) and [#12](https://github.com/bobthecooldad/sw2sc/issues/12) | Opposing blind depths rebuild in the checked unequal and equal cases. |
| [Issue #7](https://github.com/bobthecooldad/sw2sc/issues/7) | The supplied up-to-next cut rebuilds with a parallel end face. |
| [Issue #8](https://github.com/bobthecooldad/sw2sc/issues/8) | The supplied thin cut rebuilds from its saved thickness. |
| Closed-profile recovery | Both readers recover a closed sketch when its recorded arc centre and point-handle centre have distinct IDs at the same position. A checked prefix now builds its first extrusion. |
| F-039 | Older segment endpoints and construction centrelines are resolved in Python and Rust. Released in 0.19.0. |
| F-014 | Body and face colours survive verified single-body feature rebuilds. Released in 0.19.1. |
| F-006, B-021, B-030 | A checked later-format layout rebuilds as an editable tree in Python, native Rust and the WASM host. Both geometry differences and exact face comparison pass. Reference-edge ranking and recorded hole placements guide ambiguous searches. |
| B-028, F-038 | Older point and line dimension references now use their saved measures. The public audit recovered 33 point and 14 line dimensions without losing a previously delivered dimension. Unique circle recovery agrees across Python and Rust. |
| F-038 | Two independently dimensioned symmetric pairs now corroborate a missing construction reference in both readers. A checked sketch retains the recovered dimensions, and its first extrusion passes two-way geometry comparison against the previous build. |
| F-006, F-036 | Straight 3D sketch segments are written when two recorded endpoints agree with a non-construction segment. General 3D curves and path references remain open. |
| F-036 | A damaged 3D point record leaves its named lines unresolved while independently corroborated straight segments remain available. The sketch stays partial. |
| F-046 | Bounded planar draft candidates match checked prefixes. Move Face records retain distinct source faces. Face-frame projection recovers a degenerate sketch frame. A complete match for the remaining Move Face case is unverified. |
| F-032 | The checked variable-fillet layouts retain selected face pairs and named radii in both readers. The association of radii with edge ends remains open. |
| B-028, F-038 | The readers retain offsets for uniquely paired open paths with straight end caps and dimensioned source curves. Ambiguous paths remain unresolved. |
| B-028, F-038 | Completed directed-angle matching and unique parallel offset validation. Four dimensions were recovered in two public sketches, with their recorded points unchanged. |
| Reader and writer integration | Repeated Rust dimension handles restore the original curve mapping. Python reader and writer imports work in either order. |
| F-056 | Python now reads and writes supported sheet features, blends, assembly joints and patterns, and checks bounded search candidates. Remaining differences are tracked below. |

The checked issue layouts and opposing-depth cases passed the native and plugin
host geometry checks. These results cover the verified layouts. Angled or curved end faces
and unequal two-sided thin walls remain open under F-035.
The completed scopes above are recorded individually. Broader issues with remaining cases
stay in the work allocation tables until those cases are verified.

## Allocate work without duplicating it

Add a row here before starting a task. Keep the scope narrow enough for someone else to work on a
different row without editing the same feature region.

The latest local reviews have completed. No assignments are currently active.

- **TBD** means available to claim. **In progress** requires an owner/branch and a current scope.
- **Queued** work has an owner and awaits its turn.
- Do not start work in another row's active scope. Split broad issues by record layout or operation.
- Move a row out of the active table when its work is integrated. Leave the remaining work as TBD.
- Record unsuccessful experiments in the working log so nobody repeats them. An interrupted or
  crashed worker is not an active claim unless someone resumes it.

## Priority 1: shared readers that unlock whole groups

These tasks normally change `sw2sc/features.py`, the corresponding modules under
`plugin/sw2sc-core/src/features/`, and existing tests. Read the records before adding search branches.

| Issues | Work still to do | Status |
|---|---|---|
| F-032 | Variable fillets retain named radii and selected face pairs. Establish the radius-to-edge-end association and verify the rebuilt geometry. | TBD |
| F-032, F-044, F-045 | Remaining constant-radius fillet and chamfer selections, merged faces and full-round fillets. The wider-spaced groups are already fixed. Distinguish unread selections from kernel-rejected fillet surfaces. | TBD |
| F-049 | Two public sketch cases have a unique point ID under a joint line-incidence hypothesis. The unresolved line identity and relation interpretation still need independent confirmation. | TBD |
| F-038 | Two independently dimensioned symmetric pairs establish a construction midline in the checked case. Other missing handles still require record evidence. | TBD |
| B-028, F-038 | Investigate remaining ambiguous dimension references and sketch offsets. Angular dimensions now handle both line orders and the reversed ray. Offset partners require parallel, uniquely matched lines. The public audit delivered 637 of 796 dimensions, up from 633. | TBD |
| F-006, F-036 | General 3D sketches (`mo3DProfileFeature_c`): circular arc centres and endpoints occur in a public sample. Sweep orientation, incomplete handles and path selections still need record evidence. | TBD |
| B-019, B-020 | Investigate remaining class-tag drift and ambiguous arc centres in older records. Segment endpoint numbering and construction centrelines are verified under F-039. | TBD |
| F-036, F-047 | Both readers recover named plane records when class numbering drifts. External and derived sketch planes, sketch blocks, missing arc endpoints and centre selection remain to be verified. | TBD |
| F-034 | Curve patterns with genuinely curved paths or no saved spacing. Straight, uniformly spaced one-line paths are done; do not map other cases to linear patterns by guessing. | TBD |
| F-034 | Split tools stored as face/surface references. The single checked `moCompProfile_c` layout is documented; most unread splits do not use it. | TBD |
| F-034 and related classes | Other mirrors/patterns, sweeps, helical threads, combine/cavity, surfaces and sheet metal, in blocker-count order. Sheet metal is a large separate effort, not a quick reader fix. | TBD |

Sketch text is a known limitation rather than a straightforward reader task: SolidWorks stores the
words, size and placement but not the letter outlines. Do not promise an exact geometric match until
that limitation is resolved or the benchmark explicitly excludes it.

## Priority 2: rebuild search and deterministic diagnosis

These tasks primarily involve `sw2sc/verify.py`, `plugin/sw2sc-core/src/search.rs`, fillet selection
code and `tools/rebuild_triage.py`. Preserve every previously matching regression part.

| Issues | Work still to do | Status |
|---|---|---|
| F-006 | Equal and unequal opposing blind boss depths are supported by checked native and WASM builds. Check depth echoes across other layouts and end conditions. | TBD |
| F-035 | Surface and offset end references and angled ends remain open. A checked prefix builds while its later surface termination needs independent verification. | TBD |
| F-006 | A fully decoded layout times out. Profile the search and prune impossible prefixes. | TBD |
| F-006, F-035 | A fully decoded layout misses all evaluated builds. Recheck after end-condition work, then compare holes and cuts against the saved solid. | TBD |
| F-006 | General no-build cases: use `FACE_ID_2001`, mismatch signatures and prefix pruning for reproducible diagnoses. Some decoded fillet cases time out before a complete candidate and need prefix profiling. | TBD |
| B-030 | Native-matching revolved geometry rejected by the read-only host's face comparison. Obtain exact non-analytic surface evidence or host support; do not relax the threshold. | TBD |

## Priority 3: operations and kernel-bound geometry

| Issues | Work still to do | Status |
|---|---|---|
| F-046 | Planar draft candidates match checked prefixes. Move Face excludes the direction line's wrapper from selected faces and tries bounded orthogonal translations. A complete match remains unverified. Direction references, inherited face mappings and curved drafts remain open. | TBD |
| F-034 | Rigid body moves are written. Both readers skip non-finite candidates and prefer a transform after a possible frame. The checked transforms remain unchanged. Decode the remaining face selections before writing them. | TBD |
| B-007, B-009, B-010, B-012, B-013 | Thread-like windings, self-intersecting tori, trimmed cones and unsupported blends: make small public reproductions and establish upstream evidence. | TBD |

Do not patch around a SolidCraft kernel rejection with invented geometry. Use the open-source target
as the checker and prepare an upstream reproduction where the evidence points to its kernel.

## Later: assemblies, configurations and product completion

Core part conversion comes first.

| Issues | Work still to do | Status |
|---|---|---|
| F-005 | Both converters handle assembly components, placements and supported joints. Reference-plane mate sides and other layouts need further verification. | TBD |
| F-056 | Continue Python and Rust parity for sheet features, pattern selection, rebuild search and assembly joints. Reference-based candidate ranking, tab translation, rounded-edge setbacks and some solid-copy fallbacks remain open. Investigate differing STEP shell edge topology and SolidCraft measurement failures before claiming geometric equivalence. | TBD |
| F-007, F-013 | Configurations and geometry beyond the first configuration. | TBD |
| F-012 | Consistent SolidWorks Y-up to SolidCraft Z-up conversion across geometry and placements. | TBD |
| F-010, F-022, B-016 | Virtual components, linked-subassembly visibility and component visibility. | TBD |
| F-009 | Component appearances, distinct from Parasolid body/face colours (F-014). | TBD |
| F-017, F-018, F-024 and related issues | Upstream contributions, vault/release workflow and Windows packaging. Follow upstream PDM decisions rather than creating a competing server model. | TBD |

## Choosing between tasks

**B-028 / F-038 dimension retention is the current priority over new TBD feature classes.** Use the
full dimension census to choose shared record/reference fixes; do not substitute geometry-only success.

1. Prefer shared, evidence-backed reader fixes over rare one-off geometry cases.
2. Use `tools/feature_blockers.py` after a batch to re-rank the queue; counts change as readers improve.
3. Keep imported-geometry and feature-tree benchmarks separate.
4. Work in small verified batches. Python and Rust change together.
5. A local model may summarize sanitized reports or review a bounded diff, but it is not format
   evidence and never decides parity or acceptance.

## Gate for every task

1. Add a failing regression test first and watch it fail for the intended reason.
2. Implement the change in both Python and Rust.
3. Pass `python -m unittest discover -s tests` and `cargo test --release -p sw2sc-core`.
4. Build release examples and run `compare_features.py` and `compare_designs.py`: zero new differences.
5. Run the rebuild regression with a before baseline: zero previously matching parts lost.
6. Run affected NIST parts, then all 19 before a dev push. Publish exact measured counts, never
   estimates from partial runs. Private checks publish only aggregate outcomes.
7. Update [the working log](docs/development-status.md), `CHANGELOG.md`, `ISSUES.md` and `docs/dev-build.md` as applicable.
   Update this file only when work becomes available, active, blocked or integrated.
8. Run `python tools/publish.py check`. Private names, paths and geometry stay out of every commit.

## Dev release gate

Push only when a useful batch is complete and the regression gates pass with no new losses. The
release report leads with exact feature-tree matches, then decoded/rebuild counts and remaining
blockers. Imported-solid figures are diagnostics only. Use sanitized diffs and never force-push or
publish branches containing private history.
