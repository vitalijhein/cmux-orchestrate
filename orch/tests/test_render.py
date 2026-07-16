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

    def test_every_shipped_stage_template_renders(self, store):
        for stage in ("plan", "impl", "review", "compound"):
            rendered = render_prompt(store, node="n1", stage=stage)
            assert "{{context}}" not in rendered.text, stage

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
