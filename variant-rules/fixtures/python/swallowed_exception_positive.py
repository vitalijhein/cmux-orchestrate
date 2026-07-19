def silently_ignore() -> None:
    # ruleid: cmux.python.swallowed-exception
    try:
        risky_operation()
    except Exception:
        pass
