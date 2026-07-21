# ok: project.orch.operator-request-embedded-status
status = project_operator_request_status(store, nonce)
if status == "pending":
    show_as_actionable(nonce)
