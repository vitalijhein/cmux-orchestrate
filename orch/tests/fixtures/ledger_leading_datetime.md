### 2026-07-16 10:50 CU8-COW round 1 adjudicated: digest fold round 2 dispatched

- CU8-COW-DONE received (honest): tip b020c3ef6, pinned=FAIL (kill 181.00s), true_secs=TIMEOUT_900, recall EXACTLY 22 passed 1 skipped (job cu8_cow_gate_b020c3ef6_20260716T081937_f05b, git-delta staging). COW enforcement closed the correctness class but the tree still exceeds 900s: per-publication digest remains O(state).
- Hot-path profile (per stop-condition discipline): full _root_digest canonicalization in restore_validation.py:72 reached via require_install.
- Round-2 dispatch (Tier 1, 258): value-carried digest folding. Each COW-immutable node computes its digest once and carries it as a field; parents fold from child digests; _root_digest/require_install fold along the changed spine (O(delta)). Explicitly NOT an identity cache: no id()-keyed map (banned outright: Python id reuse after GC makes any id-keyed map unsound), no external memo layer, no invalidation (values never mutate). Converges require_install onto the existing delta-fold seal machinery already on the branch. Red-first: a red proving an unchanged subtree digest is not recomputed.
- Unit-set finding needs adjudication, included in round 2: 42 failed / 271 passed / 3 xfailed including unchanged restore-contract files; lane must split pre-existing vs branch-introduced by running the same selectors on staged canon (proof = both lists), fix only branch-introduced.
- Completion bar unchanged: honest pinned PASS on the combined tree; on FAIL, stop with new profile. Marker CU8-COW2-DONE tip= pinned= true_secs= unit_delta= recall_job=.

### 2026-07-16 10:58 CU8-COW2 in flight: canon unit-comparison job + red test parallel

- Mini job cu8_cow2_canon_units_da923b8a_20260716T085630_1dff (stage=implementation, submitted by 258): runs the exact 33-file selector from the failed branch gate against staged canon tip da923b8aa to split the 42 unit failures pre-existing vs branch-introduced (proof = both lists). Same git-delta staging + market_data symlink.
- Lane concurrently authoring the digest-fold red test locally (test_restore_validation.py inspected). On protocol, no intervention.

### 2026-07-16 11:04 Canon unit-comparison job rc=4 (selector bug), heads-up to 258

- DONE-sentinel trap confirmed live: job cu8_cow2_canon_units_da923b8a_20260716T085630_1dff shows state=done but the gate sentinel is CU8_CANON_UNITS_END rc=4 after 5s, ZERO tests ran. Cause: pytest collection error, tests/engine/market_structure/test_pivot_copy_on_write.py does not exist on canon da923b8aa (branch-authored COW red); the 33-file selector was taken verbatim from the branch gate and includes branch-new test files.
- Adjudication: selector bug, not a signal about pre-existing vs branch-introduced failures. The comparison is unusable and must be resubmitted with the selector filtered to files that exist in the staged canon tree; branch-new test files are branch-introduced by definition and need no canon run.
- Heads-up queued to 258 via cmux-fleet (non-interrupting; lane is 13m into the digest-fold implementation, _content_digest fields landing in frozen dataclasses via __post_init__). No scope change; completion bar unchanged (pinned=PASS, marker CU8-COW2-DONE).
- Monitor bmuit7fr5 verified alive post-compaction (no re-arm).

