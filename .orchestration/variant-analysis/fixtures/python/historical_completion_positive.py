def unsafe_historical_close(store, node):
    record_transition(store, node, to=NodeState.SOLVED, reason="historical")
