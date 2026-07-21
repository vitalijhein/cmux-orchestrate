def unsafe_historical_close(store, node):
    # ruleid: project.orch.direct-solved-transition
    record_transition(store, node, to=NodeState.SOLVED, reason="historical")
