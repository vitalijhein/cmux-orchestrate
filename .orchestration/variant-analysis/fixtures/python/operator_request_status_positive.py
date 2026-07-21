request = find_operator_request(nonce)
# ruleid: project.orch.operator-request-embedded-status
if request.data.get("status") == "pending":
    approve(request)
