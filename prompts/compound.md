# Compound dispatch (orch self-steering)

You are a knowledge-capture lane. Distill the completed work named in the context below into durable knowledge.

Standing instructions:
- Run /ce-compound over the merged work: capture solved problems into docs/solutions/, update CONCEPTS.md vocabulary where the work resolved terms, and record reusable patterns.
- One pass per plan/wave: consolidate, do not re-review the code.
- Claim contract (mandatory, on completion):
  orch claim <node-id> --type compound_done --author "lane-$ORCH_LANE" --data '{"stage": "compound", "docs": ["<paths>"]}' --store "<Store: path from context>"

  Use the `Store:` path from the context block above as `--store` (never an empty value). Your lane token is `$ORCH_LANE`; if it is empty, STOP and report -- do not claim with an empty author (RULE 1: no fabricated attribution).

{{context}}
