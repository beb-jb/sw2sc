# Development working log

This log records shareable findings and handoff information. The [roadmap](../ROADMAP.md) lists
active work and available tasks. The [clean-room notes](clean-room.md) describe the file evidence.
Keep private sample details and local diagnostics outside the repository.

## 2026-12-19 — PR 17 integration and geometry verification

- The assembly, draft and sheet metal work was integrated with the existing reader and rebuild fixes.
  The release version remains 0.19.1. Assemblies retain components, occurrences and joints.
- Rebuild acceptance requires position-sensitive geometric evidence after the metric checks.
  Equal volume, area and centre of mass alone can accept different solids. The native evaluator
  checks both differences and uses exact face evidence when a boolean is unavailable.
- Ambiguous sketch frames are ranked using straight reference edges. Recorded hole placements are
  tried before singleton point sets. The checked CTC 01 tree rebuilds with all 17 features and
  passes the host comparison. Python also rebuilt the checked ampoule and CTC 01 parts with
  matching geometry. Candidate ranking never replaces the final shape check.
- The Rust workspace passed 194 tests. Python passed 265 pytest cases with 44 skipped, and
  unittest ran 249 cases with 42 skipped. The release WASM built and all nine host cases passed,
  including the assembly with four components, eight occurrences and 14 joints.

## 2026-12-19 — directed angles and remaining feature work

- Both writers now match angular dimensions against both line orders and the reversed ray.
  The public 28-input audit delivered 637 of 796 dimensions, up from 633. Four newly
  recovered angles in two sketches solved without moving any of their 52 recorded points.
  The four tested extrusion directions passed shape comparison against the previous builds.
  Python and Rust produced the same angle constraints on both checked files.
- Offset partners now require parallel lines and a unique source. Ambiguous or invalid
  offsets remain unwritten. The public audit retained the same five offsets.
- The 3D sketch investigation found two endpoint and centre triples with equal radii in a
  public sample. The segment and relation records do not establish an unambiguous sweep
  direction. The verified straight segments remain available and the sketch stays partial.
- The Move Face direction reference in the checked CTC 03 prefix resolves to multiple
  candidate edges, including circular edges. Their endpoint chords do not establish a unique
  straight direction. The checked prefix can reach Move Face, but the complete solid remains
  unmatched. Variable fillet radius-to-end associations also remain unresolved. SolidCraft
  0.68.0's native design importer rejects variable-radius fillet rebuilds, even though its
  kernel interface exposes a variable-radius operation.
- The public Python suite passed 299 tests with eight skipped, and the native Rust suite
  passed 155 tests. Unittest ran 248 tests with eight skipped using the public fixtures.
  The complete part and remaining feature scopes stay open.
- The rebuilt WASM passed eight host cases. Each editable design passed metric and shape
  comparison against its reference. Seven passed two-way differences. One passed exact
  face comparison after a boolean difference was unavailable.

## 2026-12-19 — integration with the current main branch

- Integrated the reader and rebuild changes with the verified point, plane, offset,
  up-to-next and thin-cut fixes for issues 5, 7 and 8. The version remains 0.19.1.
- The merged Python suite passed 296 pytest cases with eight skipped. Unittest ran
  248 cases with eight skipped. The release Rust suite passed 153 tests.
- The rebuilt WASM package passed all eight host cases. Each had an editable tree,
  no imported-solid fallback and a passing two-way geometry comparison.
- Readers agreed across 219 inputs. The 172 decoded designs had seven differences
  in STEP entity sequences. A separate comparison found zero structural differences
  across the 172 designs with STEP text excluded. Full geometry equivalence for every
  differing STEP payload remains open.
- Variable-fillet radius associations and line-directed Move Face selection remain
  under investigation. The full CTC 03 solid has no verified match.

## 2026-12-19

### Symmetric sketch references

- Both readers recover a construction midline when two independently dimensioned pairs of
  parallel lines establish the same reference. Conflicting records and relations leave it unresolved.
- The checked CTC 02 sketch retains two additional dimensions. Its first extrusion matches the
  previous build by two-way geometry comparison. The complete part remains unresolved.
- The 219-file reader comparison found one changed file. The structural design comparison retained
  its previous results. Other missing references still require evidence.

### Spatial sketch records

- A damaged 3D point no longer discards independently corroborated straight segments. Any line
  named before the damage stays unresolved. The spatial sketch remains marked partial.
- The readers still require two endpoints and an agreeing non-construction segment. Arc sweep
  direction and complete path selections remain open.

### Pre-PR-17 reader verification

- The body-move reader now checks for a transform after a possible frame and
  skips non-finite candidates. A sole one-metre translation is retained. The
  previous and revised readers returned the same transforms for all 86 checked
  body-move records. Selection-count evidence remains advisory.
- Both readers now exclude the direction-line wrapper from Move Face selections. The
  bounded search includes orthogonal planar translations. The checked CTC 03 prefix
  supports a 5.08 mm movement of the two selected parallel planes. A complete rebuild
  remained unmatched after 302 seconds. Direction decoding and curved faces remain open.
- Repeated dimension handles restore the original Rust curve mapping. Python reader and
  writer imports work in either order. Both changes have regression tests.
- The release Rust library and integration tests passed 147 cases. Python passed 282
  pytest cases with 12 skipped and 239 unittest cases with 10 skipped. The rebuilt WASM
  passed all eight host cases with editable trees, no imported solids and two-way geometry
  agreement.
- The paired 86-part regression retained 84 matches and two unchanged nonmatches, with no
  process errors. The readers agreed on 219 files. The 172 decoded designs agreed after
  excluding STEP text. Differences in STEP entity sequences affected seven designs. The
  checked payloads agreed by exact faces except for one large payload whose boolean
  comparison timed out. Its metrics agreed and its full geometry remains unverified.
- The serial investigation is working on surface and offset end references. Variable
  fillet endpoint associations and remaining sketch relation operands are queued.

### SolidCraft 0.68.0 verification

- The official 0.68.0 CLI archive was checked against the release checksum. The verifier
  recognizes a recorded portable release when its executable hash and tag match the clean
  source checkout. Portable releases can be discovered without an inherited CLI setting.
- On 0.68.0, all eight WASM host cases passed. The seven supplied issue parts rebuilt as
  editable features with no imported-solid fallback and passed two-way geometry comparison.
  CTC 01 also passed exact face comparison. Four checked offset sketches solved with
  unchanged curve geometry.
- The paired 86-part regression on 0.68.0 retained 84 matches and two nonmatches, with no
  errors. The earlier 0.63.0 comparison had the same outcomes. The Python gates passed
  274 pytest cases with 12 skipped and 239 unittest cases with 10 skipped.
- The original CTC 03 Move Face search checked 769 distinct prefixes and missed one selected
  plane by 5.08 mm. A nonzero recorded sketch translation supplies an alternative origin
  through the inverse transform. Both readers retain this candidate. The first three features
  align with 18, 12 and 8 tagged reference planes when the later face offset is considered.
  The normal full rebuild still fails its gate, and Move Face selection remains open.
- With the inverse-translation candidates enabled, the paired 86-part run retained the
  same 84 matches and two nonmatches with no process errors. The rebuilt WASM passed all
  eight host cases, and the seven supplied issue parts passed two-way geometry checks with
  no imported-solid fallback. CTC 01 also passed exact face comparison.
- The current Python run passed 276 pytest cases with 12 skipped and 239 unittest cases with
  10 skipped. The Rust release library and integration tests passed 143 cases. Feature
  comparison agreed on all 219 inputs.
- The design comparison found 172 decoded designs across the 219 inputs and no
  structural differences after excluding raw STEP text. Geometric equivalence of the
  differing STEP payloads remains a separate check.
- Earlier 0.63.0 measurements below describe that release.

### Verification environment

- CLI selection now prefers the checkout's version. A build from another checkout is reported
  as stale even when the version matches. Compare both versions and the checkout before
  accepting rebuild measurements.
- The paired local regression on SolidCraft 0.63.0 retained 84 matches, with two unchanged
  nonmatches and no errors. The WASM host passed all eight cases, including two-way
  comparison for the supplied issue parts and face comparison for CTC 01.

### Capped sketch offsets

- A written Python offset was also marked as skipped. The writer now records it once.
  Both writers also recognize a closed profile made of two uniquely paired open paths and
  two straight caps. The source must be identified by driving dimensions. Arcs require a
  tangent offset line to carry the distance. Ambiguous pairs and incomplete profiles are left
  unwritten.
- The public dimension audit now delivers 605 of 770 dimensions, including 5 of 9 offsets.
  Four checked sketches solved in SolidCraft with unchanged curve geometry. The full part
  geometry remains subject to the normal rebuild comparison.
- Surface ends, variable fillets and remaining sketch relations still need independent verification.

### Rebuild search and geometric diagnosis

- A conflicting extrude class and feature name in CTC 05 led to a cut being tried before the
  matching join. The search now tries the named operation first and retains the class as a
  fallback. The corrected candidate supports both surviving reference faces at that feature.
- The next cut used a plane reference belonging to the preceding feature. The sketch's own
  reference and the negative direction support both surviving reference surfaces. The subsequent
  draft has a candidate that reproduces the angled plane. A further cut has an orientation
  and direction that support all three of its surviving analytic faces.
- A subsequent hole has a candidate plane and direction matching its three surviving analytic
  faces. A mirror of the recorded feature group reproduces six surviving tagged planes. The
  complete CTC 05 rebuild remains open. These prefix comparisons do not establish a matching
  finished solid. Continue with the following chamfers, fillet and cut.
- A previous frame search spent its time on an unchanged prefix before reaching the last
  sketch's alternative frame. The search now tries a few changes to the latest sketches first
  when extrude records conflict, followed by the usual frame and the remaining combinations.
  Both implementations retain the final geometry check.
- The earlier CTC 01 host run was stopped after more than six minutes. The revised automatic
  search matches CTC 01 in Python, and the current WASM host passed all eight supplied cases.
  Each passed the two-way geometry comparison. CTC 01 also passed the face comparison.
  The Python suite passed 261 tests with 12 skipped, and the release Rust suite passed 137.

### Reader and writer parity

- Older point and line dimension references, unique circle dimensions, 3D line segments and
  shifted relation handles have focused checks in the reader and writer. The Python and Rust
  implementations also agree on sheet-metal base and flat-pattern handling.
- The public variable-fillet example contains named radii, repeated points and selected face
  pairs. The point-to-edge-end association remains under investigation. Check it against an
  independently rebuilt prefix before emitting a variable fillet.
- End-face references can use an earlier class number alongside a locally declared end-face
  class. Both readers now recognize an undeclared class only when all of its references share
  a value and trailing word seen in the declared end-face records. The CTC 05 fillet exposed
  this difference. Its finishing sequence still needs a complete geometry comparison.
- CTC 05 also shows a cut face inherited from an earlier feature. A local topology probe can
  generate chamfer candidates when that relationship is allowed. The subsequent fillet still
  fails in the target kernel, so the probe remains diagnostic work.

### Previously allocated work and prefix verification

- The earlier check of older point and line dimension layouts recovered 47 public dimensions
  with no previously delivered dimensions lost. That audit delivered 600 of 770 dimensions,
  including 316 of 330 point-to-point dimensions. The capped-offset update above gives the
  latest offset count.
- Straight 3D sketch wires require two recorded endpoints and a matching non-construction segment.
  Arc centres and endpoints were found in a public example. Sweep orientation and path references
  still need independent evidence.
- The Move Face reader retains distinct source face references in both implementations. A bounded
  search now tries planar faces from the rebuilt prefix in both offset directions. The CTC 03
  search reached candidates, but no complete match was verified. The CTC 05 chamfer needs an
  inherited face mapping and its later fillet still fails.
- Variable-fillet records retain the checked face pairs and named radii. The proposed nearest
  endpoint association failed the geometric check. The variable blends remain pending.
- Prefix evaluation now excludes later sketches. A later sketch solver failure previously blocked
  evaluation of earlier faces. A focused regression covers this case in Python and Rust follows
  the same prefix rule.

### Verification

- Python passed 264 tests with 12 skipped. The unittest gate passed 234 tests with 10 skipped.
  The release Rust suite passed 139 tests and the WASM build completed.
- The feature comparison found no differences or errors across 219 files. The default design
  comparison found seven STEP text differences across 172 fully decoded designs in those files.
  A separate comparison found zero structural differences across the 172 decoded designs with
  STEP content excluded. The seven STEP text differences remain unverified for geometric equivalence.
- The paired rebuild check retained 84 previous matches and two unchanged nonmatches with no
  errors. The WASM host passed all eight supplied cases. The checked public issue solids passed
  two-way geometry comparison, and CTC 01 also passed face comparison.
- Variable fillets, surface ends and remaining sketch relations require independent verification before integration.

### Pre-PR-17 worktree verification

- Repeated Rust dimension handles now restore the original curve mapping. Python reader and
  writer imports work in either order. The public dimension audit remains 605 of 770 delivered.
- CTC 03 records a direction and a line reference. Its line payload resembles a selected-face
  wrapper and was being counted as a face. Both implementations now exclude that reference
  from the selection. Moving the two parallel planes by 5.08 mm aligns the checked tagged
  planes. The readers try bounded orthogonal translation candidates. The line direction and
  the complete CTC 03 solid remain unresolved.
- The release Rust suite passed 147 tests. Python passed 282 pytest cases with 12 skipped and
  239 unittest cases with 10 skipped. The rebuilt WASM host passed all eight cases, each with
  an editable tree and a two-way geometry match on SolidCraft 0.68.0.
- The paired 86-part run retained 84 matches and two unchanged nonmatches, with no errors.
  Feature readers agreed on 219 inputs. Across 172 decoded designs, structure agreed with
  STEP payloads excluded. Seven designs differed in STEP entity sequences. Exact-face checks
  passed for five public payloads and five of six local payloads. The remaining large payload
  matched metrics and awaits a conclusive geometry comparison.

### Body-move transform verification

- Both readers skip non-finite transform candidates and prefer a later transform when the
  first candidate may be a frame. A sole one-metre translation remains available as a fallback.
  A comparison of 86 body-move records found no changes to the previously decoded transforms.
- The release Rust suite passed 148 tests. Python passed 285 pytest cases with 12 skipped and
  242 unittest cases with 10 skipped. The rebuilt WASM host passed eight cases with editable
  trees, matching metrics and two-way geometry checks.
- The rebuilt readers agreed across 219 files. Design structure agreed across 172 decoded
  designs with STEP payloads excluded. Seven designs differed in STEP entity sequences,
  and those differences remain subject to the geometry checks described above.

### Face-frame projection

- Both readers recover valid in-plane candidates when the stored first axis is
  oblique to the face normal. The checked CTC 03 prefix now matches the
  reference cylinder for the next hole. The complete solid remains under
  verification.
- The frame audit checked 21 public inputs and found no invalid new frames.
  The release Rust suite passed 149 tests. Python passed 286 pytest cases with
  12 skipped and 242 unittest cases with 10 skipped. The rebuilt WASM host
  passed eight cases with editable trees and two-way geometry matches.
- The readers agreed across 219 files. The 172 decoded designs had no
  structural differences with STEP payloads excluded. Seven designs differed
  in STEP entity sequences and still need geometric verification.

### Closed sketch recovery

- A public CTC 05 2012 prefix exposed coincident arc centres with different point IDs.
  Both readers now recover the two recorded straight segments when the complete
  non-construction profile closes and the arc centres agree within the sketch tolerance.
  A distinct-centre negative test remains unresolved as intended.
- The first extrusion builds after the change. The later surface-end selection and
  full-part geometry remain under F-035 investigation.
### Closed sketch recovery verification

- Both readers recover recorded straight segments when the complete closed
  profile has coincident arc centres with distinct point IDs. Distinct centres
  remain unresolved. The checked CTC 05 first extrusion now builds.
- The public audit covered 21 inputs and changed only the checked sketch.
  Pytest passed 288 cases with 12 skipped and the release Rust suite passed
  150 tests. The rebuilt WASM host passed all eight editable-tree cases with
  two-way geometry checks on SolidCraft 0.68.0.
- Readers agreed across 219 files. The 172 decoded designs agreed structurally
  with STEP content excluded. Seven designs differed in STEP entity sequences
  and remain subject to geometric verification.
- CTC 05 surface-end selection and complete-solid verification remain open
  under F-035.
