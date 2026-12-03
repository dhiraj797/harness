"""Finds the real source code behind each step of the audit trail.

Snippets are read from the actual files at runtime (never copied by hand),
so what the page shows is always the code that really ran.
"""

import inspect
import textwrap

from harness import agent, tools
from harness.agent import Event

AGENT_SOURCE = inspect.getsource(agent).splitlines()
TOOLS_SOURCE = inspect.getsource(tools).splitlines()

# Tools that have their own function in tools.py; the others are a few
# lines inside run_tool().
TOOL_FUNCTIONS = {
    "calculator": tools.calculator,
    "csv_query": tools.csv_query,
    "csv_summary": tools.csv_summary,
}


def _lines(source: list[str], anchor: str, count: int, before: int = 0) -> str:
    """Return `count` lines starting at the first line containing `anchor`."""
    for i, line in enumerate(source):
        if anchor in line:
            start = max(i - before, 0)
            return textwrap.dedent("\n".join(source[start : i + count]))
    raise LookupError(f"Anchor not found: {anchor!r}")  # caught by tests if code changes


def _join(*parts: str) -> str:
    return "\n# ...\n".join(parts)


ASK_MODEL = _lines(AGENT_SOURCE, "response = client.messages.create(", 1)
RUN_TOOLS = _lines(AGENT_SOURCE, "# ---- 3. Run the tools", 5)
SAFETY_CHECK = _lines(AGENT_SOURCE, "if config.safety_checks and block.name in DANGEROUS_TOOLS:", 6)
RUN_ONE_TOOL = _lines(AGENT_SOURCE, "result, is_error = run_tool(", 1)
FINAL_ANSWER = _lines(AGENT_SOURCE, 'if response.stop_reason != "tool_use":', 4)
SHOW_THINKING = _lines(AGENT_SOURCE, 'if block.type == "thinking"', 2, before=1)
STEP_LIMIT = _lines(AGENT_SOURCE, "for step in range(1, config.max_steps + 1):", 1) + "\n# ... loop body ...\n" + _lines(
    AGENT_SOURCE, 'f"Step limit reached', 4, before=2
)
STOP_REASONS = _lines(AGENT_SOURCE, "# ---- 2. Did the model finish?", 7)
API_ERRORS = _lines(AGENT_SOURCE, "try:", 7)


def _tool_code(tool_name: str) -> str:
    """The code that ran for one tool, plus the dispatcher line that called it."""
    if tool_name in TOOL_FUNCTIONS:
        dispatch = _lines(TOOLS_SOURCE, f'if name == "{tool_name}":', 2)
        return _join(dispatch, inspect.getsource(TOOL_FUNCTIONS[tool_name]).rstrip())
    if f'if name == "{tool_name}":' in "\n".join(TOOLS_SOURCE):
        return _lines(TOOLS_SOURCE, f'if name == "{tool_name}":', {"list_files": 2, "read_file": 5}.get(tool_name, 3))
    return _lines(TOOLS_SOURCE, 'raise ValueError(f"Unknown tool', 1)


def _tool_name(event: Event) -> str:
    return event.title.split(":")[-1].strip().split()[-1]


def code_for(event: Event) -> tuple[str, str]:
    """Return (file name, code) for an audit-trail event."""
    if event.kind == "thinking":
        return "harness/agent.py", _join(ASK_MODEL, SHOW_THINKING)
    if event.kind == "tool_call":
        return "harness/agent.py", _join(ASK_MODEL, RUN_TOOLS)
    if event.kind == "blocked":
        return "harness/agent.py", SAFETY_CHECK
    if event.kind == "tool_result":
        return "harness/tools.py", _join(RUN_ONE_TOOL, _tool_code(_tool_name(event)))
    if event.kind == "answer":
        return "harness/agent.py", FINAL_ANSWER
    if event.kind == "stopped" and event.title.startswith("Step limit"):
        return "harness/agent.py", STEP_LIMIT
    if event.kind == "stopped":
        return "harness/agent.py", STOP_REASONS
    return "harness/agent.py", API_ERRORS


EXPLANATIONS = {
    "thinking": "The model plans its next move before acting.",
    "tool_call": "The model can't open files or run code itself, so it asks the harness to run a tool.",
    "tool_result": "The harness runs the real Python code and sends the result back to the model.",
    "blocked": "A harness rule stopped a risky action before it happened. The model is told it needs a human.",
    "answer": "The model stopped asking for tools, so the harness shows its final answer.",
    "error": "Something went wrong talking to the model. The harness stops and shows a clear message.",
}


def explain(event: Event) -> str:
    """A one-line, plain-English description of what a step means."""
    if event.kind == "stopped" and event.title.startswith("Step limit"):
        return "The harness ended the loop at the step limit, so the agent can't run (and spend) forever."
    if event.kind == "stopped":
        return "The model stopped early, and the harness reports why instead of failing silently."
    return EXPLANATIONS.get(event.kind, "")
