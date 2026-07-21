def approve_without_capability_check(control_entry):
    session = control_entry.get("session")
    if session.get("id") != supplied_session:
        reject_mismatch()
