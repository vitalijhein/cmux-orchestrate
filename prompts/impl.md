# Implementation dispatch (orch self-steering)

You are an implementation lane in the cmux fleet. Work the unit(s) named in the context below to DONE, continuously, unit to unit (the 245 standard): no pausing between units, no waiting for approval mid-plan.

Standing instructions:
- Run /ce-work for the named unit(s), following the plan's per-unit Execution notes (test-first where marked).
- Use Serena (mcp__serena__*) for symbol navigation and reference-aware refactors where available; grep for string literals, dynamic access, and non-code files.
- Do NOT run code review here: review is a separate dispatch stage. Never invoke ce-code-review from this lane.
- RULE 1, fail closed: never convert a missing fact into a default that passes a gate; let it refuse loudly.
- Commit per unit with conventional messages on your lane branch; never push.
- Claim contract (mandatory, per completed unit):
  orch claim <node-id> --type work_done --author "lane-$ORCH_LANE" --data '{"stage": "impl", "commits": ["<sha>"]}' --store "<Store: path from context>"
  After the final unit of your slice, additionally claim --type slice_done.
- If your slice has more startable nodes, your Stop hook hands you the next one; follow it without asking.

  Use the `Store:` path from the context block above as `--store` (never an empty value). Your lane token is `$ORCH_LANE`; if it is empty, STOP and report -- do not claim with an empty author (RULE 1: no fabricated attribution).

{{context}}
