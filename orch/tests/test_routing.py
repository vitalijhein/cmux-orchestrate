"""Static task-class routing: (class template, dispatch stage) -> profile.

Fail-closed everywhere: unknown stage, unmapped key, missing template
assignment, missing or malformed config all refuse -- no default model
ever gets fabricated (RULE 1).
"""

import json
import shlex

import pytest

from orch import cli
from orch.graph import spawn
from orch.lifecycle import NodeState
from orch.routing import (
    DISPATCH_STAGES,
    LaunchProfile,
    RoutingError,
    load_routing,
    resolve_route,
)
from orch.stages import assign_template
from orch.store import Store


def _codex_invocation(model: str, effort: str) -> str:
    return (
        f"codex --model {model}"
        f" -c 'model_reasoning_effort=\"{effort}\"'"
    )


@pytest.fixture
def store(tmp_path) -> Store:
    s = Store.init("proj", root_base=tmp_path / "orchestrate")
    spawn(s, "n1", initial_state=NodeState.DISPATCHABLE)
    return s


class TestShippedConfig:
    """The real routing.json is the contract; assert against it directly."""

    def test_docs_impl_routes_to_a_cheap_profile(self, store):
        assign_template(store, "n1", "docs")
        profile = resolve_route(store, node="n1", stage="impl")
        assert isinstance(profile, LaunchProfile)
        assert profile.agent_invocation
        assert profile.model

    def test_review_model_differs_from_impl_model(self, store):
        # Covers origin AE6: review routes to a different model than impl.
        assign_template(store, "n1", "tier2-impl")
        impl = resolve_route(store, node="n1", stage="impl")
        review = resolve_route(store, node="n1", stage="review")
        assert impl.model != review.model

    @pytest.mark.parametrize("template", ["tier1-impl", "tier2-impl"])
    def test_variant_analysis_has_an_explicit_full_route(self, store, template):
        assign_template(store, "n1", template)

        profile = resolve_route(store, node="n1", stage="variant-analysis")

        assert profile.agent_invocation.startswith("codex ")
        assert profile.model
        assert profile.effort

    def test_every_shipped_key_has_a_complete_profile(self):
        routing = load_routing()
        assert routing  # shipped config is non-empty
        for key, profile in routing.items():
            template, _, stage = key.rpartition(".")
            assert template and stage in DISPATCH_STAGES, key
            argv = shlex.split(profile.agent_invocation)
            assert argv[0] in {"claude", "codex"}, key
            assert profile.model and profile.effort, key


class TestFailClosed:
    def test_unknown_dispatch_stage_refused(self, store):
        assign_template(store, "n1", "tier2-impl")
        with pytest.raises(RoutingError, match="dispatch stage"):
            resolve_route(store, node="n1", stage="merge")

    def test_unmapped_key_refused_with_known_keys(self, store):
        assign_template(store, "n1", "gate-only")
        with pytest.raises(RoutingError, match="gate-only.impl"):
            resolve_route(store, node="n1", stage="impl")

    def test_node_without_class_template_refused(self, store):
        with pytest.raises(RoutingError, match="template"):
            resolve_route(store, node="n1", stage="impl")

    def test_missing_config_refuses(self, tmp_path):
        with pytest.raises(RoutingError, match="routing config"):
            load_routing(path=tmp_path / "absent.json")

    def test_invalid_json_refuses(self, tmp_path):
        bad = tmp_path / "routing.json"
        bad.write_text("{not json")
        with pytest.raises(RoutingError, match="not valid JSON"):
            load_routing(path=bad)

    def test_profile_missing_field_refuses(self, tmp_path):
        bad = tmp_path / "routing.json"
        bad.write_text(json.dumps({"docs.impl": {"agent_invocation": "codex"}}))
        with pytest.raises(RoutingError, match="docs.impl"):
            load_routing(path=bad)

    def test_profile_extra_field_refuses(self, tmp_path):
        bad = tmp_path / "routing.json"
        bad.write_text(
            json.dumps(
                {
                    "docs.impl": {
                        "agent_invocation": _codex_invocation("m", "medium"),
                        "model": "m",
                        "effort": "medium",
                        "surprise": True,
                    }
                }
            )
        )
        with pytest.raises(RoutingError, match="surprise"):
            load_routing(path=bad)

    @pytest.mark.parametrize("field", ["agent_invocation", "model", "effort"])
    @pytest.mark.parametrize("value", [42, True, "", "   "])
    def test_profile_fields_are_strict_nonempty_strings(
        self, tmp_path, field, value
    ):
        bad = tmp_path / "routing.json"
        profile = {
            "agent_invocation": _codex_invocation("m", "medium"),
            "model": "m",
            "effort": "medium",
        }
        profile[field] = value
        bad.write_text(json.dumps({"docs.impl": profile}))
        with pytest.raises(RoutingError, match=field):
            load_routing(path=bad)

    def test_key_with_unknown_stage_suffix_refuses(self, tmp_path):
        bad = tmp_path / "routing.json"
        bad.write_text(
            json.dumps(
                {
                    "docs.merge": {
                        "agent_invocation": _codex_invocation("m", "e"),
                        "model": "m",
                        "effort": "e",
                    }
                }
            )
        )
        with pytest.raises(RoutingError, match="docs.merge"):
            load_routing(path=bad)

    def test_key_with_unknown_template_prefix_refuses(self, tmp_path):
        bad = tmp_path / "routing.json"
        bad.write_text(
            json.dumps(
                {
                    "typo-template.impl": {
                        "agent_invocation": _codex_invocation("m", "e"),
                        "model": "m",
                        "effort": "e",
                    }
                }
            )
        )

        with pytest.raises(RoutingError, match="unknown class template"):
            load_routing(path=bad)

    @pytest.mark.parametrize(
        "alias", ["cm", "cy", "cyk", "cyd", "claudep", "claudepk"]
    )
    def test_shell_alias_agent_invocation_refuses(self, tmp_path, alias):
        bad = tmp_path / "routing.json"
        bad.write_text(
            json.dumps(
                {
                    "docs.impl": {
                        "agent_invocation": alias,
                        "model": "m",
                        "effort": "e",
                    }
                }
            )
        )

        with pytest.raises(RoutingError, match="full codex or claude invocation"):
            load_routing(path=bad)

    @pytest.mark.parametrize(
        "invocation",
        [
            "./codex --model m -c model_reasoning_effort=high",
            "/tmp/claude --model m --effort high",
            "PATH=./attacker codex --model m -c model_reasoning_effort=high",
        ],
    )
    def test_qualified_or_environment_wrapped_executable_refuses(
        self, tmp_path, invocation
    ):
        bad = tmp_path / "routing.json"
        bad.write_text(
            json.dumps(
                {
                    "docs.impl": {
                        "agent_invocation": invocation,
                        "model": "m",
                        "effort": "high",
                    }
                }
            )
        )

        with pytest.raises(RoutingError, match="unsupported executable"):
            load_routing(path=bad)

    @pytest.mark.parametrize(
        ("invocation", "model", "effort", "message"),
        [
            (_codex_invocation("actual", "high"), "declared", "high", "model"),
            (_codex_invocation("m", "medium"), "m", "high", "effort"),
        ],
    )
    def test_agent_invocation_must_match_declared_intent(
        self, tmp_path, invocation, model, effort, message
    ):
        bad = tmp_path / "routing.json"
        bad.write_text(
            json.dumps(
                {
                    "docs.impl": {
                        "agent_invocation": invocation,
                        "model": model,
                        "effort": effort,
                    }
                }
            )
        )
        with pytest.raises(RoutingError, match=message):
            load_routing(path=bad)

    @pytest.mark.parametrize(
        "suffix",
        [
            ">> out.log",
            "<< EOF",
            ">&2",
            "\necho unexpected",
            "`echo unexpected`",
            "$(echo unexpected)",
        ],
    )
    def test_agent_invocation_refuses_shell_composition(self, tmp_path, suffix):
        bad = tmp_path / "routing.json"
        bad.write_text(
            json.dumps(
                {
                    "docs.impl": {
                        "agent_invocation": f"{_codex_invocation('m', 'high')} {suffix}",
                        "model": "m",
                        "effort": "high",
                    }
                }
            )
        )

        with pytest.raises(RoutingError):
            load_routing(path=bad)

    @pytest.mark.parametrize(
        "invocation",
        [
            "codex -- --model m -c model_reasoning_effort=high",
            (
                "codex --model m --model other"
                " -c model_reasoning_effort=high"
            ),
            (
                "codex --model m -c model_reasoning_effort=high"
                " -c model_reasoning_effort=low"
            ),
        ],
    )
    def test_agent_invocation_refuses_ambiguous_selectors(
        self, tmp_path, invocation
    ):
        bad = tmp_path / "routing.json"
        bad.write_text(
            json.dumps(
                {
                    "docs.impl": {
                        "agent_invocation": invocation,
                        "model": "m",
                        "effort": "high",
                    }
                }
            )
        )

        with pytest.raises(RoutingError):
            load_routing(path=bad)

    def test_agent_invocation_refuses_malformed_shell_quoting(self, tmp_path):
        bad = tmp_path / "routing.json"
        bad.write_text(
            json.dumps(
                {
                    "docs.impl": {
                        "agent_invocation": "codex --model m -c 'unterminated",
                        "model": "m",
                        "effort": "high",
                    }
                }
            )
        )

        with pytest.raises(RoutingError, match="not valid shell syntax"):
            load_routing(path=bad)

    @pytest.mark.parametrize(
        ("invocation", "model", "effort", "message"),
        [
            ("claude --model actual --effort high", "declared", "high", "model"),
            ("claude --model m --effort low", "m", "high", "effort"),
        ],
    )
    def test_claude_invocation_must_match_declared_intent(
        self, tmp_path, invocation, model, effort, message
    ):
        bad = tmp_path / "routing.json"
        bad.write_text(
            json.dumps(
                {
                    "docs.impl": {
                        "agent_invocation": invocation,
                        "model": model,
                        "effort": effort,
                    }
                }
            )
        )

        with pytest.raises(RoutingError, match=message):
            load_routing(path=bad)

    def test_agent_invocation_is_not_coupled_to_lanes_registry(self, tmp_path):
        routing = tmp_path / "routing.json"
        routing.write_text(
            json.dumps(
                {
                    "docs.impl": {
                        "agent_invocation": (
                            "claude --permission-mode acceptEdits"
                            " --model opus-4.8 --effort high"
                        ),
                        "model": "opus-4.8",
                        "effort": "high",
                    }
                }
            )
        )

        assert load_routing(path=routing)["docs.impl"].agent_invocation.startswith(
            "claude "
        )


class TestProjectOverride:
    """U2: a project's .orchestration/routing.json overrides the plugin default,
    resolved by walking cwd upward (resolve_project_file). Per-project isolation:
    tct and mirror-os each carry their own routing without touching the other."""

    def _write_project_routing(self, cwd, payload):
        d = cwd / ".orchestration"
        d.mkdir(parents=True, exist_ok=True)
        (d / "routing.json").write_text(json.dumps(payload), encoding="utf-8")

    def test_project_routing_overrides_plugin_default(self, store, tmp_path):
        assign_template(store, "n1", "docs")
        proj = tmp_path / "repo"
        proj.mkdir()
        self._write_project_routing(
            proj,
            {
                "docs.impl": {
                    "agent_invocation": _codex_invocation("PROJECT-MODEL", "low"),
                    "model": "PROJECT-MODEL",
                    "effort": "low",
                }
            },
        )
        profile = resolve_route(store, node="n1", stage="impl", cwd=proj)
        assert profile.model == "PROJECT-MODEL"
        assert profile.agent_invocation == _codex_invocation("PROJECT-MODEL", "low")

    def test_no_project_routing_falls_to_plugin_default(self, store, tmp_path):
        assign_template(store, "n1", "docs")
        work = tmp_path / "nowhere"
        work.mkdir()
        via_cwd = resolve_route(store, node="n1", stage="impl", cwd=work)
        via_default = resolve_route(store, node="n1", stage="impl")
        assert via_cwd.model == via_default.model

    def test_malformed_project_routing_fails_closed(self, store, tmp_path):
        assign_template(store, "n1", "docs")
        proj = tmp_path / "repo"
        d = proj / ".orchestration"
        d.mkdir(parents=True)
        (d / "routing.json").write_text("{not json", encoding="utf-8")
        with pytest.raises(RoutingError, match="not valid JSON"):
            resolve_route(store, node="n1", stage="impl", cwd=proj)

    def test_explicit_path_wins_over_project_cwd(self, store, tmp_path):
        assign_template(store, "n1", "docs")
        proj = tmp_path / "repo"
        self._write_project_routing(
            proj,
            {
                "docs.impl": {
                    "agent_invocation": _codex_invocation("PROJECT", "low"),
                    "model": "PROJECT",
                    "effort": "low",
                }
            },
        )
        explicit = tmp_path / "explicit.json"
        explicit.write_text(
            json.dumps(
                {
                    "docs.impl": {
                        "agent_invocation": _codex_invocation("EXPLICIT", "high"),
                        "model": "EXPLICIT",
                        "effort": "high",
                    }
                }
            )
        )
        profile = resolve_route(
            store, node="n1", stage="impl", path=explicit, cwd=proj
        )
        assert profile.model == "EXPLICIT"

    def test_load_routing_cwd_only_resolves_project(self, tmp_path):
        proj = tmp_path / "repo"
        self._write_project_routing(
            proj,
            {
                "docs.impl": {
                    "agent_invocation": _codex_invocation("P", "low"),
                    "model": "P",
                    "effort": "low",
                }
            },
        )
        routing = load_routing(cwd=proj)
        assert set(routing) == {"docs.impl"}


class TestCli:
    def test_route_verb_prints_exact_invocation(self, store, capsys):
        assign_template(store, "n1", "docs")
        profile = resolve_route(store, node="n1", stage="impl")

        rc = cli.main(
            ["route", "n1", "--stage", "impl", "--store", str(store.root)]
        )

        assert rc == 0
        output = capsys.readouterr().out
        assert f"model={profile.model} effort={profile.effort}" in output
        assert f"agent invocation: {profile.agent_invocation}" in output
        assert "lane group" not in output.lower()

    def test_route_verb_prints_profile_json(self, store, capsys):
        assign_template(store, "n1", "docs")
        rc = cli.main(
            ["route", "n1", "--stage", "impl", "--json", "--store", str(store.root)]
        )
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["agent_invocation"].startswith(("codex ", "claude "))
        assert "lane_group" not in payload
        assert payload["model"]

    def test_route_verb_refusal_is_nonzero(self, store, capsys):
        rc = cli.main(
            ["route", "n1", "--stage", "impl", "--store", str(store.root)]
        )
        assert rc != 0
