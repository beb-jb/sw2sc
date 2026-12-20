# Development working log

This log records shareable findings and handoff information. The [roadmap](../ROADMAP.md)
lists open work and [clean-room notes](clean-room.md) describe the format evidence.
Keep detailed local diagnostics in the ignored working log. Describe inputs by their
record structure and behavior. Avoid file-specific tests, identifiers and expectations.

## 2026-12-20 — PR 17 integration and verification

- Aligned the Python reader and writer with the Rust implementations for supported
  sketch records, blends, sheet features, patterns, assembly placements and joints.
  The release remains 0.19.1. Rust remains the active plugin path.
- Rebuild acceptance uses position-sensitive geometry checks after the metric checks.
  The native evaluator checks both differences and uses exact face evidence when a
  boolean is unavailable. The checked point, plane, offset, opposing-depth, up-to-next
  and thin-cut layouts passed the host geometry checks.
- Deferred point insertion while resolving one-ended lines in modern sketch streams.
  This removes spurious endpoint candidates. Feature-name recovery also rejects paths
  and validates class and node tags. Synthetic tests cover both changes.
- The paired 22-part regression retained 16 matches, with zero lost matches and zero
  unverified pairs. Six parts remained unmatched on both runs. A successful process
  alone does not establish a geometric match.
- The release Rust suite passed 194 tests. The release WASM built, plugin validation
  reported no errors, and nine host cases passed. Python passed 364 pytest cases with
  29 skipped. Unittest ran 264 cases with 29 skipped.
- Across 393 public inputs, 336 feature projections agreed, 27 differed and 30 were
  rejected by both readers. The design comparison found 67 differences, with 30 inputs
  rejected by both readers. It compared STEP entity sequences and model structure.
  These results do not establish geometric equivalence for differing STEP payloads.
- A paired, time-bounded inventory resolved 328 reader differences and 173 design
  differences, with no new differences among completed pairs. One input exceeded the
  short limit in both versions. A longer check also confirmed an existing design
  difference. The remaining baseline checks exceeded the longer limit.
- Independent SolidCraft imports showed two close metric comparisons and one open
  shell for which the Rust output could not be measured. Both STEP outputs contain
  the same number of advanced faces in that case, with different edge counts.
  The cause and geometric equivalence remain unverified.

## Open verification

- Continue Python and Rust alignment with synthetic record and geometry tests.
- Investigate differing STEP shell edge topology and measurement failures.
- Verify source-face associations and full solids for surface ends, variable fillets
  and general Move Face operations. Retain the imported solid until the full gate passes.
