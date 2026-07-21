"""Dispatch-stage prompt templates: one hardcoded part, one context slot.

The rendered prompt's version is the sha256 of the prompt file, recorded
on the dispatch capture so template-vs-outcome stays measurable from the
store alone.
"""

import hashlib
import json

import pytest

from orch import cli
from orch.capture import capture_dispatch_attempted
from orch.graph import spawn
from orch.lifecycle import NodeState
from orch.render import PROMPTS_DIR, RenderError, render_prompt
from orch.stages import assign_template
from orch.store import Store


@pytest.fixture
def store(tmp_path) -> Store:
    s = Store.init("proj", root_base=tmp_path / "orchestrate")
    spawn(s, "n1", title="Wire the widget", initial_state=NodeState.DISPATCHABLE)
    return s


class TestRender:
    def test_rendered_prompt_carries_hardcoded_part_and_context(self, store):
        assign_template(store, "n1", "tier2-impl")
        rendered = render_prompt(store, node="n1", stage="impl")
        source = (PROMPTS_DIR / "impl.md").read_text(encoding="utf-8")
        hardcoded = source.split("{{context}}")[0]
        assert rendered.text.startswith(hardcoded)
        assert "n1" in rendered.text
        assert "Wire the widget" in rendered.text
        assert "tier2-impl" in rendered.text
        assert rendered.template_version == hashlib.sha256(
            source.encode("utf-8")
        ).hexdigest()

    def test_impl_runs_ce_plan_before_ce_work_in_the_same_session(self, store):
        rendered = render_prompt(store, node="n1", stage="impl")

        assert "same session" in rendered.text
        assert "never use a separate planning session" in rendered.text
        assert rendered.text.index("`/ce-plan`") < rendered.text.index("`/ce-work`")

    def test_every_shipped_stage_template_renders(self, store):
        for stage in ("plan", "impl", "variant-analysis", "review", "compound"):
            rendered = render_prompt(store, node="n1", stage=stage)
            assert "{{context}}" not in rendered.text, stage

    def test_variant_analysis_prompt_pins_exhaustive_search_contract(self, store):
        rendered = render_prompt(store, node="n1", stage="variant-analysis")

        assert "Serena" in rendered.text
        assert "search signature" in rendered.text
        assert "disposition" in rendered.text
        assert "regression guard" in rendered.text
        assert "--stage variant-analysis" in rendered.text

    def test_extra_context_is_appended_into_the_slot(self, store):
        rendered = render_prompt(
            store, node="n1", stage="impl", extra_context="Focus on the parser."
        )
        assert "Focus on the parser." in rendered.text

    def test_template_edit_changes_version(self, store, tmp_path):
        custom = tmp_path / "prompts"
        custom.mkdir()
        (custom / "impl.md").write_text("v1\n{{context}}\n")
        first = render_prompt(store, node="n1", stage="impl", prompts_dir=custom)
        (custom / "impl.md").write_text("v2\n{{context}}\n")
        second = render_prompt(store, node="n1", stage="impl", prompts_dir=custom)
        assert first.template_version != second.template_version


class TestRenderFailClosed:
    def test_unknown_stage_refused(self, store):
        with pytest.raises(RenderError, match="dispatch stage"):
            render_prompt(store, node="n1", stage="merge")

    def test_missing_prompt_file_refused(self, store, tmp_path):
        empty = tmp_path / "prompts"
        empty.mkdir()
        with pytest.raises(RenderError, match="impl"):
            render_prompt(store, node="n1", stage="impl", prompts_dir=empty)

    def test_zero_context_slots_refused(self, store, tmp_path):
        custom = tmp_path / "prompts"
        custom.mkdir()
        (custom / "impl.md").write_text("no slot here\n")
        with pytest.raises(RenderError, match="exactly one"):
            render_prompt(store, node="n1", stage="impl", prompts_dir=custom)

    def test_two_context_slots_refused(self, store, tmp_path):
        custom = tmp_path / "prompts"
        custom.mkdir()
        (custom / "impl.md").write_text("{{context}}\n{{context}}\n")
        with pytest.raises(RenderError, match="exactly one"):
            render_prompt(store, node="n1", stage="impl", prompts_dir=custom)


class TestCaptureVersion:
    def test_capture_records_template_version(self, store):
        event = capture_dispatch_attempted(
            store, node="n1", lane="cm", prompt="p", template_version="abc123"
        )
        assert event.data["template_version"] == "abc123"

    def test_capture_without_version_has_no_field(self, store):
        event = capture_dispatch_attempted(store, node="n1", lane="cm", prompt="p")
        assert "template_version" not in event.data


class TestProjectPromptOverride:
    """U3: a project's .orchestration/prompts/<stage>.md overrides just that ONE
    stage; stages without an override fall to the plugin default (per-stage
    granularity, R3)."""

    def _write_project_prompt(self, cwd, stage, body):
        d = cwd / ".orchestration" / "prompts"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{stage}.md").write_text(body, encoding="utf-8")

    def test_project_overrides_one_stage_only(self, store, tmp_path):
        assign_template(store, "n1", "tier2-impl")
        proj = tmp_path / "repo"
        proj.mkdir()
        self._write_project_prompt(proj, "impl", "PROJECT-IMPL\n{{context}}\n")
        impl = render_prompt(store, node="n1", stage="impl", cwd=proj)
        assert impl.text.startswith("PROJECT-IMPL")
        assert impl.template_version == hashlib.sha256(
            b"PROJECT-IMPL\n{{context}}\n"
        ).hexdigest()
        # review has no project override -> plugin default is used
        review = render_prompt(store, node="n1", stage="review", cwd=proj)
        plugin_review = (PROMPTS_DIR / "review.md").read_text(encoding="utf-8")
        assert review.template_version == hashlib.sha256(
            plugin_review.encode("utf-8")
        ).hexdigest()

    def test_no_project_prompts_dir_uses_plugin_defaults(self, store, tmp_path):
        assign_template(store, "n1", "tier2-impl")
        work = tmp_path / "nowhere"
        work.mkdir()
        via_cwd = render_prompt(store, node="n1", stage="impl", cwd=work)
        via_default = render_prompt(store, node="n1", stage="impl")
        assert via_cwd.template_version == via_default.template_version

    def test_explicit_prompts_dir_wins_over_project_cwd(self, store, tmp_path):
        assign_template(store, "n1", "tier2-impl")
        proj = tmp_path / "repo"
        self._write_project_prompt(proj, "impl", "PROJECT-IMPL\n{{context}}\n")
        explicit = tmp_path / "explicit"
        explicit.mkdir()
        (explicit / "impl.md").write_text("EXPLICIT-IMPL\n{{context}}\n")
        rendered = render_prompt(
            store, node="n1", stage="impl", prompts_dir=explicit, cwd=proj
        )
        assert rendered.text.startswith("EXPLICIT-IMPL")

    def test_malformed_project_prompt_fails_closed(self, store, tmp_path):
        assign_template(store, "n1", "tier2-impl")
        proj = tmp_path / "repo"
        self._write_project_prompt(proj, "impl", "no slot here\n")
        with pytest.raises(RenderError, match="exactly one"):
            render_prompt(store, node="n1", stage="impl", cwd=proj)

    def test_invalid_utf8_project_prompt_fails_closed(self, store, tmp_path):
        # A project prompt with invalid UTF-8 raises UnicodeDecodeError (a
        # ValueError, not OSError); it must surface as a typed RenderError, not
        # escape the CLI's (OrchError, OSError, JSONDecodeError) catch.
        assign_template(store, "n1", "tier2-impl")
        proj = tmp_path / "repo"
        d = proj / ".orchestration" / "prompts"
        d.mkdir(parents=True)
        (d / "impl.md").write_bytes(b"\xff\xfe not valid utf-8 {{context}}")
        with pytest.raises(RenderError, match="could not be read"):
            render_prompt(store, node="n1", stage="impl", cwd=proj)


class TestCli:
    def test_render_verb_json_carries_text_and_version(self, store, capsys):
        assign_template(store, "n1", "docs")
        rc = cli.main(
            [
                "template", "render", "n1", "--stage", "impl", "--json",
                "--store", str(store.root),
            ]
        )
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["template_version"]
        assert "n1" in payload["text"]


class TestRenderContext:
    def test_unregistered_node_refused(self, store):
        with pytest.raises(RenderError, match="not registered"):
            render_prompt(store, node="ghost", stage="impl")

    def test_context_carries_literal_store_path(self, store):
        rendered = render_prompt(store, node="n1", stage="impl")
        assert f"Store: {store.root}" in rendered.text
