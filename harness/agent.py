"""The agent loop: the heart of the harness.

    1. Send the conversation (plus tool definitions) to the model.
    2. If the model asks to use tools, the harness checks and runs them.
    3. Send the tool results back and repeat.
    4. Stop when the model gives a final answer or a limit is reached.

`run_agent` is a *generator*: it `yield`s an Event at every step, so the
web page can show the trace live while the agent is still working.
"""

from dataclasses import dataclass, field

import anthropic

from harness.tools import DANGEROUS_TOOLS, TOOL_DEFINITIONS, run_tool
from harness.workspace import Workspace

SYSTEM_PROMPT = """You are a careful data assistant working inside a demo app.
The user's files live in a workspace that you can only reach through your tools.
- Look at the data with tools before answering. Never guess numbers.
- Use the calculator for any arithmetic, even simple sums.
- Keep the final answer short: lead with the result, then one or two lines on how you got it.
"""


@dataclass
class HarnessConfig:
    """The switches shown in the sidebar. Each one is a harness feature."""

    use_tools: bool = True
    use_system_prompt: bool = True
    safety_checks: bool = True
    max_steps: int = 8
    effort: str = "low"  # how hard the model thinks: low / medium / high


@dataclass
class Event:
    kind: str  # "thinking", "tool_call", "tool_result", "blocked", "answer", "stopped", "error"
    title: str
    detail: str = ""
    step: int = 0


@dataclass
class RunStats:
    model_calls: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    events: list[Event] = field(default_factory=list)


def run_agent(client, model: str, task: str, ws: Workspace, config: HarnessConfig, stats: RunStats):
    messages = [{"role": "user", "content": task}]

    request = {
        "model": model,
        "max_tokens": 16000,
        "thinking": {"type": "adaptive", "display": "summarized"},
        "output_config": {"effort": config.effort},
    }
    if config.use_tools:
        request["tools"] = TOOL_DEFINITIONS
    if config.use_system_prompt:
        request["system"] = SYSTEM_PROMPT

    for step in range(1, config.max_steps + 1):
        # ---- 1. Ask the model --------------------------------------------
        try:
            response = client.messages.create(messages=messages, **request)
        except anthropic.APIConnectionError:
            yield Event("error", "Could not reach the model", "Check the network and endpoint settings.", step)
            return
        except anthropic.AuthenticationError:
            yield Event("error", "The API key was rejected", "Check ANTHROPIC_FOUNDRY_API_KEY.", step)
            return
        except anthropic.NotFoundError:
            yield Event("error", "Model not found", f"Is there a deployment named '{model}'? Set CLAUDE_MODEL.", step)
            return
        except anthropic.RateLimitError:
            yield Event("error", "Rate limited", "Too many requests. Wait a moment and try again.", step)
            return
        except anthropic.APIStatusError as e:
            yield Event("error", f"API error {e.status_code}", str(e.message), step)
            return

        stats.model_calls += 1
        stats.input_tokens += response.usage.input_tokens
        stats.output_tokens += response.usage.output_tokens

        # Show the model's thinking summary, if it shared one.
        for block in response.content:
            if block.type == "thinking" and block.thinking.strip():
                yield Event("thinking", "Model is thinking", block.thinking, step)

        # Always append the full response (thinking blocks included) unchanged.
        messages.append({"role": "assistant", "content": response.content})

        # ---- 2. Did the model finish? ------------------------------------
        if response.stop_reason == "refusal":
            yield Event("stopped", "The model declined this request", "", step)
            return
        if response.stop_reason == "max_tokens":
            yield Event("stopped", "The answer hit the output length limit", "", step)
            return
        if response.stop_reason != "tool_use":
            text = "\n".join(b.text for b in response.content if b.type == "text")
            yield Event("answer", "Final answer", text, step)
            return

        # ---- 3. Run the tools the model asked for ------------------------
        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            stats.tool_calls += 1
            yield Event("tool_call", f"Model asked for: {block.name}", _format_args(block.input), step)

            if config.safety_checks and block.name in DANGEROUS_TOOLS:
                result, is_error = (
                    f"Blocked by harness safety policy: '{block.name}' is not allowed. "
                    "Tell the user this action needs a human."
                ), True
                yield Event("blocked", f"Harness BLOCKED {block.name}", result, step)
            else:
                try:
                    result, is_error = run_tool(ws, block.name, block.input), False
                except Exception as e:  # report the error to the model so it can recover
                    result, is_error = f"Error: {e}", True
                yield Event("tool_result", f"Harness ran {block.name}", result, step)

            tool_results.append(
                {"type": "tool_result", "tool_use_id": block.id, "content": result, "is_error": is_error}
            )

        # ---- 4. Send all results back in ONE message, then loop -----------
        messages.append({"role": "user", "content": tool_results})

    yield Event(
        "stopped",
        f"Step limit reached ({config.max_steps})",
        "The harness stopped the loop so it can't run forever.",
        config.max_steps,
    )


def _format_args(args: dict) -> str:
    return ", ".join(f"{k}={v!r}" for k, v in args.items()) or "(no arguments)"
