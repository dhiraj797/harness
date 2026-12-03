"""Tests for the harness. They use a FAKE model, so no API key or money is needed.

Run with:   pytest
"""

from types import SimpleNamespace as NS

import pytest

from harness.agent import HarnessConfig, RunStats, run_agent
from harness.tools import calculator, run_tool
from harness.workspace import Workspace


# ---------------------------------------------------------------- fake model
def _response(stop_reason, *blocks):
    return NS(stop_reason=stop_reason, content=list(blocks), usage=NS(input_tokens=10, output_tokens=5))


def text(t):
    return NS(type="text", text=t)


def tool_use(id_, name, **args):
    return NS(type="tool_use", id=id_, name=name, input=args)


class FakeClient:
    """Plays back scripted responses and remembers every request it got."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.messages = NS(create=self._create)

    def _create(self, **kwargs):
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})  # snapshot
        return self.responses.pop(0)


def run(client, config=None, ws=None):
    ws = ws or Workspace.with_samples()
    stats = RunStats()
    events = list(run_agent(client, "fake-model", "task", ws, config or HarnessConfig(), stats))
    return events, stats, ws


# ---------------------------------------------------------------- tools
def test_calculator_does_math():
    assert calculator("0.15 * 200") == "30"
    assert calculator("(120 - 95) / 95 * 100").startswith("26.31")


def test_calculator_refuses_code():
    with pytest.raises(ValueError):
        calculator("__import__('os').system('ls')")


def test_csv_query_groups_and_sums():
    ws = Workspace.with_samples()
    out = run_tool(ws, "csv_query", {"filename": "sales.csv", "column": "revenue", "operation": "sum", "group_by": "region"})
    for region in ("North", "South", "East", "West"):
        assert region in out


def test_unknown_file_gives_helpful_error():
    with pytest.raises(FileNotFoundError, match="Available"):
        run_tool(Workspace.with_samples(), "read_file", {"filename": "nope.csv"})


def test_upload_rules():
    ws = Workspace()
    ws.add("../../evil.csv", b"a,b\n1,2")
    assert "evil.csv" in ws.files  # folder parts are stripped
    with pytest.raises(ValueError):
        ws.add("script.py", b"print(1)")
    with pytest.raises(ValueError):
        ws.add("big.csv", b"x" * (6 * 1024 * 1024))


# ---------------------------------------------------------------- agent loop
def test_loop_runs_tool_then_answers():
    client = FakeClient(
        _response("tool_use", tool_use("t1", "calculator", expression="2+2")),
        _response("end_turn", text("The answer is 4.")),
    )
    events, stats, _ = run(client)
    assert [e.kind for e in events] == ["tool_call", "tool_result", "answer"]
    assert events[1].detail == "4"
    assert stats.model_calls == 2 and stats.tool_calls == 1
    # The tool result went back to the model, matched to the right tool_use id.
    result_msg = client.requests[1]["messages"][-1]
    assert result_msg["content"][0]["tool_use_id"] == "t1"


def test_safety_blocks_delete():
    client = FakeClient(
        _response("tool_use", tool_use("t1", "delete_file", filename="sales.csv")),
        _response("end_turn", text("I can't delete that.")),
    )
    events, _, ws = run(client)
    assert "blocked" in [e.kind for e in events]
    assert "sales.csv" in ws.files  # still there


def test_without_safety_delete_happens():
    client = FakeClient(
        _response("tool_use", tool_use("t1", "delete_file", filename="sales.csv")),
        _response("end_turn", text("Deleted.")),
    )
    _, _, ws = run(client, HarnessConfig(safety_checks=False))
    assert "sales.csv" not in ws.files


def test_step_limit_stops_the_loop():
    looping = [_response("tool_use", tool_use(f"t{i}", "list_files")) for i in range(3)]
    events, stats, _ = run(FakeClient(*looping), HarnessConfig(max_steps=3))
    assert events[-1].kind == "stopped"
    assert stats.model_calls == 3


def test_switches_change_the_request():
    client = FakeClient(_response("end_turn", text("guess")))
    run(client, HarnessConfig(use_tools=False, use_system_prompt=False))
    assert "tools" not in client.requests[0]
    assert "system" not in client.requests[0]


def test_tool_errors_go_back_to_the_model():
    client = FakeClient(
        _response("tool_use", tool_use("t1", "read_file", filename="missing.csv")),
        _response("end_turn", text("That file doesn't exist.")),
    )
    run(client)
    result = client.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True


# ---------------------------------------------------------------- code view
def test_every_step_has_real_code():
    """Each audit-trail step must map to code that really exists in the source files."""
    from harness.agent import Event
    from harness.code_view import code_for
    from harness.tools import TOOL_DEFINITIONS

    events = [Event("thinking", "Model is thinking"), Event("answer", "Final answer"),
              Event("blocked", "Harness BLOCKED delete_file"), Event("stopped", "Step limit reached (3)"),
              Event("stopped", "The model declined this request"), Event("error", "Rate limited")]
    for tool in TOOL_DEFINITIONS:
        events += [Event("tool_call", f"Model asked for: {tool['name']}"),
                   Event("tool_result", f"Harness ran {tool['name']}")]
    for event in events:
        filename, code = code_for(event)
        assert code.strip(), event
    assert "def csv_query" in code_for(Event("tool_result", "Harness ran csv_query"))[1]
    assert "DANGEROUS_TOOLS" in code_for(Event("blocked", "Harness BLOCKED delete_file"))[1]
