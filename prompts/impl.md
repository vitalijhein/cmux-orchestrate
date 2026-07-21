# Implementation dispatch (orch self-steering)

You are an implementation lane in the cmux fleet. Work the unit(s) named in the context below to DONE, continuously, unit to unit (the 245 standard): no pausing between units, no waiting for approval mid-plan.

Standing instructions:
- In this same session, run `/ce-plan` first for the named unit(s). Read the
  resulting plan completely and retain its context. Only after `/ce-plan` has
  finished successfully, run `/ce-work` against that exact plan. Never start
  `/ce-work` directly, never use a separate planning session, and never dispatch
  planning to another lane.
- Use Serena (mcp__serena__*) for symbol navigation and reference-aware refactors where available; grep for string literals, dynamic access, and non-code files.
- Do NOT run code review here: review is a separate dispatch stage. Never invoke ce-code-review from this lane.
- RULE 1, fail closed: never convert a missing fact into a default that passes a gate; let it refuse loudly.
- Commit per unit with conventional messages on your lane branch; never push.
- Before implementation completion, run the existing variant-rule corpus,
  abstract the mechanism (not the symptom), and commit a durable defect-class
  guard with a positive and near-negative fixture under
  `.orchestration/variant-analysis/`. Prefer OpenGrep when it can soundly express
  the class. A dynamic project-native test requires a concrete inexpressibility
  rationale and still requires meaningful Serena, ripgrep, ast-grep, and
  OpenGrep queries. Run `orch variant-rules check` and
  `orch variant-rules test`; never substitute a dummy rule.
- Generate the completion evidence with
  `orch variant-rules packet --guard <namespaced-id>` and include that exact
  object as `variant_guard` in the lease-bound `work_done` claim. The guard and
  fixtures must be present in the committed implementation tip before review.
- Claim contract (mandatory, per completed unit): first run
  `orch variant-rules packet --guard <namespaced-id> --revision <sha>` and copy
  its exact JSON object into `variant_guard`, then record:
  orch claim <node-id> --type work_done --author "lane-$ORCH_LANE" --data '{"stage":"impl","commits":["<sha>"],"variant_guard":<exact-packet-object>}' --store "<Store: path from context>"
  After the final unit of your slice, additionally claim --type slice_done.
- If your slice has more startable nodes, your Stop hook hands you the next one; follow it without asking.

  Use the `Store:` path from the context block above as `--store` (never an empty value). Your lane token is `$ORCH_LANE`; if it is empty, STOP and report -- do not claim with an empty author (RULE 1: no fabricated attribution).

{{context}}
