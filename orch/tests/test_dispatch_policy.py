"""Closed dispatch-policy and completion-evidence contracts."""

from pathlib import Path

import pytest

from orch.dispatch_policy import (
    DispatchPolicy,
    PolicyContractError,
    PolicyViolation,
    validate_completion_evidence,
    validate_mutation_ceiling,
    validate_mutation_path,
)


def _policy(tmp_path: Path, **updates: object) -> DispatchPolicy:
    checkout = tmp_path / "checkout"
    checkout.mkdir(exist_ok=True)
    payload: dict[str, object] = {
        "schema_version": 1,
        "source_file_ceiling": 2,
        "generated_artifact_treatment": "count",
        "allowed_generated_paths": [],
        "permitted_checkout_paths": [str(checkout)],
        "browser_authority": "deny",
        "local_renderer_authority": [],
    }
    payload.update(updates)
    return DispatchPolicy.from_mapping(payload)


def test_policy_defaults_are_explicit_and_fail_closed():
    policy = DispatchPolicy.from_mapping({})

    assert policy.to_mapping() == {
        "schema_version": 1,
        "source_file_ceiling": 0,
        "generated_artifact_treatment": "count",
        "allowed_generated_paths": [],
        "permitted_checkout_paths": [],
        "browser_authority": "deny",
        "local_renderer_authority": [],
    }


@pytest.mark.parametrize(
    "payload",
    [
        {"unknown": True},
        {"schema_version": 2},
        {"schema_version": 1.0},
        {"source_file_ceiling": True},
        {"source_file_ceiling": -1},
        {"generated_artifact_treatment": "guess"},
        {"generated_artifact_treatment": []},
        {"allowed_generated_paths": ["../generated/**"]},
        {"allowed_generated_paths": ["/absolute/generated/**"]},
        {"permitted_checkout_paths": ["relative"]},
        {"browser_authority": True},
        {"browser_authority": "prompt"},
        {"browser_authority": []},
        {"local_renderer_authority": ["../renderer"]},
    ],
)
def test_policy_rejects_open_or_ambiguous_values(payload):
    with pytest.raises(PolicyContractError):
        DispatchPolicy.from_mapping(payload)


@pytest.mark.parametrize(
    "updates",
    [
        {"source_file_ceiling": -1},
        {"generated_artifact_treatment": "guess"},
        {"permitted_checkout_paths": (Path("relative"),)},
        {"browser_authority": "guess"},
        {"local_renderer_authority": ("../renderer",)},
    ],
)
def test_direct_policy_construction_cannot_bypass_validation(updates):
    with pytest.raises(PolicyContractError):
        DispatchPolicy(**updates)


def test_mutation_path_accepts_checkout_relative_target(tmp_path):
    policy = _policy(tmp_path)
    checkout = policy.permitted_checkout_paths[0]

    target = validate_mutation_path(
        Path("src/new.py"),
        policy=policy,
        cwd=checkout,
    )

    assert target == checkout / "src" / "new.py"


def test_mutation_path_rejects_outside_and_symlink_escape(tmp_path):
    policy = _policy(tmp_path)
    checkout = policy.permitted_checkout_paths[0]
    outside = tmp_path / "outside"
    outside.mkdir()
    (checkout / "linked").symlink_to(outside, target_is_directory=True)

    with pytest.raises(PolicyViolation, match="outside permitted checkout"):
        validate_mutation_path(
            Path("../outside/value.txt"), policy=policy, cwd=checkout
        )
    with pytest.raises(PolicyViolation, match="symlink"):
        validate_mutation_path(
            checkout / "linked" / "value.txt", policy=policy, cwd=checkout
        )


def test_mutation_path_rejects_hard_link_escape(tmp_path):
    policy = _policy(tmp_path)
    checkout = policy.permitted_checkout_paths[0]
    outside = tmp_path / "outside.txt"
    outside.write_text("shared")
    linked = checkout / "linked.txt"
    linked.hardlink_to(outside)

    with pytest.raises(PolicyViolation, match="hard-linked"):
        validate_mutation_path(linked, policy=policy, cwd=checkout)


def test_completion_ceiling_counts_generated_by_default(tmp_path):
    policy = _policy(tmp_path, source_file_ceiling=1)
    checkout = policy.permitted_checkout_paths[0]
    changed = [checkout / "src.py", checkout / "generated.json"]

    with pytest.raises(PolicyViolation, match="source-file ceiling 1"):
        validate_completion_evidence(
            policy,
            changed_paths=changed,
            generated_paths=[checkout / "generated.json"],
        )


def test_mutation_ceiling_refuses_the_next_distinct_path(tmp_path):
    policy = _policy(tmp_path, source_file_ceiling=1)
    checkout = policy.permitted_checkout_paths[0]

    with pytest.raises(PolicyViolation, match="source-file ceiling 1"):
        validate_mutation_ceiling(
            checkout / "second.py",
            policy=policy,
            cwd=checkout,
            changed_paths=[checkout / "first.py"],
        )


def test_mutation_ceiling_allows_reediting_an_already_changed_path(tmp_path):
    policy = _policy(tmp_path, source_file_ceiling=1)
    checkout = policy.permitted_checkout_paths[0]

    validate_mutation_ceiling(
        checkout / "first.py",
        policy=policy,
        cwd=checkout,
        changed_paths=[checkout / "first.py"],
    )


def test_mandated_variant_guard_artifacts_never_consume_source_budget(tmp_path):
    policy = _policy(tmp_path, source_file_ceiling=1)
    checkout = policy.permitted_checkout_paths[0]
    guard = checkout / ".orchestration/variant-analysis/guard.yml"
    positive = checkout / ".orchestration/variant-analysis/fixtures/positive.py"
    negative = checkout / ".orchestration/variant-analysis/fixtures/negative.py"

    evidence = validate_completion_evidence(
        policy,
        changed_paths=[checkout / "src.py", guard, positive, negative],
    )

    assert evidence.counted_source_paths == (checkout / "src.py",)
    assert set(evidence.excluded_generated_paths) == {guard, positive, negative}


def test_completion_can_exclude_declared_generated_artifacts(tmp_path):
    policy = _policy(
        tmp_path,
        source_file_ceiling=1,
        generated_artifact_treatment="exclude_declared",
        allowed_generated_paths=["generated.json"],
    )
    checkout = policy.permitted_checkout_paths[0]

    evidence = validate_completion_evidence(
        policy,
        changed_paths=[checkout / "src.py", checkout / "generated.json"],
        generated_paths=[checkout / "generated.json"],
    )

    assert evidence.counted_source_paths == (checkout / "src.py",)
    assert evidence.excluded_generated_paths == (checkout / "generated.json",)


def test_completion_rejects_generated_declaration_outside_changed_paths(tmp_path):
    policy = _policy(
        tmp_path,
        generated_artifact_treatment="exclude_declared",
        allowed_generated_paths=["*.json"],
    )
    checkout = policy.permitted_checkout_paths[0]

    with pytest.raises(PolicyViolation, match="not present in changed-path evidence"):
        validate_completion_evidence(
            policy,
            changed_paths=[checkout / "src.py"],
            generated_paths=[checkout / "unobserved.json"],
        )


def test_worker_cannot_masquerade_source_as_generated_without_operator_allowlist(
    tmp_path,
):
    policy = _policy(
        tmp_path,
        source_file_ceiling=0,
        generated_artifact_treatment="exclude_declared",
        allowed_generated_paths=["artifacts/**"],
    )
    checkout = policy.permitted_checkout_paths[0]

    with pytest.raises(PolicyViolation, match="not operator-allowed"):
        validate_completion_evidence(
            policy,
            changed_paths=[checkout / "src" / "production.py"],
            generated_paths=[checkout / "src" / "production.py"],
        )
