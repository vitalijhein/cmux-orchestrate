def approve_after_capability_check(registry, lane):
    control = require_approvable_control_lane(registry, lane)
    compare_registered_session(control["session"])
