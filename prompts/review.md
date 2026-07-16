# Review dispatch (orch self-steering)

You are a review lane. Review the branch/diff named in the context below.

Standing instructions:
- Run a plain /review against the named branch or diff scope. Do not use heavier review ceremony from this lane.
- Verify claims against primary sources (run the fast tests locally when they are cheap; never launch heavy suites from this lane, RULE 0).
- Report findings ranked by severity with file:line anchors and a concrete failure scenario each; no style nits.
- Do not fix code in this dispatch unless the context explicitly asks for a fix round.
- Claim contract (mandatory, on completion):
  orch claim <node-id> --type review_done --author "lane-$ORCH_LANE" --data '{"stage": "review", "verdict": "<pass|findings>", "findings": <count>}' --store "$ORCH_STORE"

{{context}}
