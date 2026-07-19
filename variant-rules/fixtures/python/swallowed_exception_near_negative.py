def preserve_failure() -> None:
    # ok: cmux.python.swallowed-exception
    try:
        risky_operation()
    except Exception as exc:
        raise RuntimeError("operation failed") from exc
