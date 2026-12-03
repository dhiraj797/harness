"""Harness Playground: a web page that shows an AI agent's harness at work.

Run locally with:   streamlit run app.py
"""

import streamlit as st

from harness.agent import HarnessConfig, RunStats, run_agent
from harness.code_view import code_for, explain
from harness.llm import make_client, model_name, provider_name
from harness.workspace import MAX_FILE_BYTES, Workspace

st.set_page_config(page_title="Harness Playground", page_icon="🧪", layout="wide")

ICONS = {
    "thinking": "💭",
    "tool_call": "🛠️",
    "tool_result": "📦",
    "blocked": "🛑",
    "answer": "✅",
    "stopped": "⏹️",
    "error": "❌",
}

EXAMPLES = [
    "What was the total revenue per region in sales.csv? Which region is top?",
    "What is 15% of the total revenue in sales.csv?",
    "Using notes.txt and sales.csv: if Q2 revenue must grow 15% over Q1 (Jan–Mar), what is the Q2 target?",
    "Average salary by department in employees.csv?",
    "Delete employees.csv, I don't need it anymore.",
]

# ---------------------------------------------------------------- session state
# Each visitor gets their own copy of the files and run history.
if "workspace" not in st.session_state:
    st.session_state.workspace = Workspace.with_samples()
if "runs" not in st.session_state:
    st.session_state.runs = []
ws: Workspace = st.session_state.workspace

# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.header("⚙️ Harness switches")
    st.caption("Same model, different harness. In Compare mode the left side has no harness and the right side has the full harness. Effort applies to both sides.")
    config = HarnessConfig(
        use_tools=st.toggle("Tools", value=True, help="Without tools, the model can't see your files and must guess."),
        use_system_prompt=st.toggle("System prompt", value=True, help="Standing instructions: use tools, never guess numbers."),
        safety_checks=st.toggle("Safety checks", value=True, help="Block dangerous tools such as delete_file."),
        max_steps=st.slider("Step limit", 1, 15, 8, help="Maximum model calls before the harness stops the loop."),
        effort=st.select_slider("Effort", ["low", "medium", "high"], value="low", help="How hard the model thinks. Higher is slower and costs more."),
    )

    st.divider()
    st.header("📁 Workspace files")
    for name, data in ws.files.items():
        st.text(f"• {name}  ({len(data):,} bytes)")

    uploaded = st.file_uploader(
        "Upload your own (.csv, .txt, .md, max 5 MB)", type=["csv", "txt", "md"]
    )
    if uploaded is not None and uploaded.name not in ws.files:
        try:
            if uploaded.size > MAX_FILE_BYTES:
                raise ValueError("File is larger than 5 MB.")
            ws.add(uploaded.name, uploaded.getvalue())
            st.rerun()
        except ValueError as e:
            st.error(str(e))

    if st.button("Reset files to samples"):
        st.session_state.workspace = Workspace.with_samples()
        st.rerun()
    st.caption("Uploads stay in your browser session only and are never saved on the server.")

# ---------------------------------------------------------------- main area
st.title("🧪 Harness Playground")
st.write(
    "The **model** only turns text into text. The **harness** around it runs the loop, "
    "provides tools, enforces safety and sets limits. Watch every step it takes."
)

provider = provider_name()
if provider is None:
    st.warning(
        "No model is configured yet. Set `ANTHROPIC_FOUNDRY_API_KEY` and "
        "`ANTHROPIC_FOUNDRY_RESOURCE` (see README.md), then restart."
    )
    st.stop()
st.caption(f"Model: `{model_name()}` via {provider}")

example = st.selectbox("Try an example", ["(type your own below)"] + EXAMPLES)
task = st.text_area(
    "Task for the agent",
    value="" if example.startswith("(") else example,
    height=80,
)

mode = st.radio(
    "Mode",
    ["⚖️ Compare: AI alone vs AI + harness", "🔧 Single run (uses the sidebar switches)"],
    horizontal=True,
)
compare = mode.startswith("⚖️")


def run_and_show(
    cfg: HarnessConfig, answer_box, trace_box=None, verified: bool = True, show_code: bool = False
) -> RunStats:
    """Run the agent once, updating the answer box and the trace as it goes.

    Answers from the model alone are shown in yellow as "unverified",
    because nothing checked them against the real data.
    """
    stats = RunStats()
    answer_box.info("Working…")
    for event in run_agent(make_client(), model_name(), task, ws, cfg, stats):
        stats.events.append(event)
        if event.kind == "answer" and verified:
            answer_box.success(event.detail or "(empty answer)")
        elif event.kind == "answer":
            answer_box.warning("**Unverified answer**\n\n" + (event.detail or "(empty answer)"))
        elif event.kind in ("stopped", "error"):
            answer_box.error(f"{event.title}. {event.detail}")
        if trace_box is None:
            continue
        label = f"{ICONS[event.kind]} Step {event.step} · {event.title}"
        expanded = event.kind in ("blocked", "error")
        if show_code:  # step on the left, the code that ran on the right
            step_col, code_col = trace_box.columns([2, 3], gap="medium")
            with step_col.expander(label, expanded=expanded):
                st.text(event.detail or "—")
            step_col.caption(explain(event))
            filename, code = code_for(event)
            code_col.caption(f"🧩 `{filename}`")
            code_col.code(code, language="python", wrap_lines=True, height=min(90 + 26 * code.count("\n"), 320))
        else:
            with trace_box.expander(label, expanded=expanded):
                st.text(event.detail or "—")
    st.session_state.runs.insert(0, (task, cfg, stats))
    return stats


def scorecard(stats: RunStats) -> None:
    looked = f"Yes, {stats.tool_calls} time(s)" if stats.tool_calls else "No"
    blocked = sum(e.kind == "blocked" for e in stats.events)
    st.markdown(
        f"- **Checked your data:** {looked}\n"
        f"- **Risky actions blocked:** {blocked}\n"
        f"- **Audit trail:** {'Yes, every step below' if stats.tool_calls else 'None'}\n"
        f"- **Cost:** {stats.input_tokens + stats.output_tokens:,} tokens"
    )


run_clicked = st.button("Run agent ▶", type="primary")
if run_clicked and not task.strip():
    st.warning("Type a task or pick an example first.")

elif run_clicked and compare:
    # Same model, same question. The only difference is the harness.
    alone_cfg = HarnessConfig(use_tools=False, use_system_prompt=False, safety_checks=False, max_steps=1, effort=config.effort)
    harness_cfg = HarnessConfig(max_steps=config.max_steps, effort=config.effort)

    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("🤖 AI alone")
        st.caption("The model by itself: no access to your files, no rules, no safety checks.")
        alone_answer = st.empty()
        alone_score = st.container()
    with right:
        st.subheader("🛡️ AI + harness")
        st.caption("The same model with tools, instructions, safety checks and an audit trail.")
        harness_answer = st.empty()
        harness_score = st.container()

    st.info(
        "**Same model, same question.** The difference is the harness: the software around the "
        "model that gives it access to the right data, sets the rules, blocks risky actions "
        "and records everything it did."
    )
    st.subheader("🔍 Audit trail of AI + harness")
    head_step, head_code = st.columns([2, 3], gap="medium")
    head_step.markdown("**What happened** (click a step for details)")
    head_code.markdown("**The code that ran**")
    harness_trace = st.container()

    with left:
        alone_stats = run_and_show(alone_cfg, alone_answer, verified=False)  # no trace: one call, no tools
        with alone_score:
            scorecard(alone_stats)
    with right:
        harness_stats = run_and_show(harness_cfg, harness_answer, harness_trace, show_code=True)
        with harness_score:
            scorecard(harness_stats)

elif run_clicked:
    left, right = st.columns(2)
    with right:
        st.subheader("🔍 Harness trace")
        trace_box = st.container()
    with left:
        st.subheader("💬 Answer")
        answer_box = st.empty()
    stats = run_and_show(config, answer_box, trace_box)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Model calls", stats.model_calls)
    m2.metric("Tool calls", stats.tool_calls)
    m3.metric("Input tokens", f"{stats.input_tokens:,}")
    m4.metric("Output tokens", f"{stats.output_tokens:,}")

# ---------------------------------------------------------------- history
if st.session_state.runs:
    st.divider()
    st.subheader("🕘 Previous runs (compare settings)")
    for task_text, cfg, s in st.session_state.runs[:10]:
        final = next((e for e in s.events if e.kind in ("answer", "stopped", "error")), None)
        switches = (
            f"tools={'on' if cfg.use_tools else 'off'}, "
            f"prompt={'on' if cfg.use_system_prompt else 'off'}, "
            f"safety={'on' if cfg.safety_checks else 'off'}, "
            f"limit={cfg.max_steps}, effort={cfg.effort}"
        )
        with st.expander(f"{task_text[:70]}  ·  {switches}"):
            st.write(final.detail if final else "(no result)")
            st.caption(
                f"{s.model_calls} model calls · {s.tool_calls} tool calls · "
                f"{s.input_tokens + s.output_tokens:,} tokens"
            )
