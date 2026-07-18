"""Static task-class routing: (class template, dispatch stage) -> profile.

Fail-closed everywhere: unknown stage, unmapped key, missing template
assignment, missing or malformed config all refuse -- no default model
ever gets fabricated (RULE 1).
"""

import json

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
        assert profile.lane_group
        assert profile.model

    def test_review_model_differs_from_impl_model(self, store):
        # Covers origin AE6: review routes to a different model than impl.
        assign_template(store, "n1", "tier2-impl")
        impl = resolve_route(store, node="n1", stage="impl")
        review = resolve_route(store, node="n1", stage="review")
        assert impl.model != review.model

    def test_every_shipped_key_has_a_complete_profile(self):
        routing = load_routing()
        assert routing  # shipped config is non-empty
        for key, profile in routing.items():
            template, _, stage = key.rpartition(".")
            assert template and stage in DISPATCH_STAGES, key
            assert profile.lane_group and profile.model and profile.effort, key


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
        bad.write_text(json.dumps({"docs.impl": {"lane_group": "cm"}}))
        with pytest.raises(RoutingError, match="docs.impl"):
            load_routing(path=bad)

    def test_profile_extra_field_refuses(self, tmp_path):
        bad = tmp_path / "routing.json"
        bad.write_text(
            json.dumps(
                {
                    "docs.impl": {
                        "lane_group": "cm",
                        "model": "m",
                        "effort": "medium",
                        "surprise": True,
                    }
                }
            )
        )
        with pytest.raises(RoutingError, match="surprise"):
            load_routing(path=bad)

    @pytest.mark.parametrize("field", ["lane_group", "model", "effort"])
    @pytest.mark.parametrize("value", [42, True, "", "   "])
    def test_profile_fields_are_strict_nonempty_strings(
        self, tmp_path, field, value
    ):
        bad = tmp_path / "routing.json"
        profile = {"lane_group": "cm", "model": "m", "effort": "medium"}
        profile[field] = value
        bad.write_text(json.dumps({"docs.impl": profile}))
        with pytest.raises(RoutingError, match=field):
            load_routing(path=bad)

    def test_key_with_unknown_stage_suffix_refuses(self, tmp_path):
        bad = tmp_path / "routing.json"
        bad.write_text(
            json.dumps(
                {"docs.merge": {"lane_group": "cm", "model": "m", "effort": "e"}}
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
                        "lane_group": "cm",
                        "model": "m",
                        "effort": "e",
                    }
                }
            )
        )

        with pytest.raises(RoutingError, match="unknown class template"):
            load_routing(path=bad)

    def test_unknown_launcher_profile_refuses(self, tmp_path):
        bad = tmp_path / "routing.json"
        bad.write_text(
            json.dumps(
                {
                    "docs.impl": {
                        "lane_group": "no-such-launcher",
                        "model": "m",
                        "effort": "e",
                    }
                }
            )
        )

        with pytest.raises(RoutingError, match="unknown launcher profile"):
            load_routing(path=bad)

    def test_launcher_profile_is_not_coupled_to_lanes_registry(self, tmp_path):
        routing = tmp_path / "routing.json"
        routing.write_text(
            json.dumps(
                {
                    "docs.impl": {
                        "lane_group": "claudep",
                        "model": "opus-4.8",
                        "effort": "high",
                    }
                }
            )
        )

        assert load_routing(path=routing)["docs.impl"].lane_group == "claudep"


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
            {"docs.impl": {"lane_group": "cy", "model": "PROJECT-MODEL", "effort": "low"}},
        )
        profile = resolve_route(store, node="n1", stage="impl", cwd=proj)
        assert profile.model == "PROJECT-MODEL"
        assert profile.lane_group == "cy"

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
            {"docs.impl": {"lane_group": "cy", "model": "PROJECT", "effort": "low"}},
        )
        explicit = tmp_path / "explicit.json"
        explicit.write_text(
            json.dumps(
                {"docs.impl": {"lane_group": "cm", "model": "EXPLICIT", "effort": "high"}}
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
            {"docs.impl": {"lane_group": "cy", "model": "P", "effort": "low"}},
        )
        routing = load_routing(cwd=proj)
        assert set(routing) == {"docs.impl"}


class TestCli:
    def test_route_verb_prints_profile_json(self, store, capsys):
        assign_template(store, "n1", "docs")
        rc = cli.main(
            ["route", "n1", "--stage", "impl", "--json", "--store", str(store.root)]
        )
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["lane_group"]
        assert payload["model"]

    def test_route_verb_refusal_is_nonzero(self, store, capsys):
        rc = cli.main(
            ["route", "n1", "--stage", "impl", "--store", str(store.root)]
        )
        assert rc != 0
