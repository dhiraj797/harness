"""Harness Playground: a web page that shows an AI agent's harness at work.

Run locally with:   streamlit run app.py
"""

import streamlit as st

from harness.agent import HarnessConfig, RunStats, run_agent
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
    st.caption("Same model, different harness. Flip these and compare the results.")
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
    "provides tools, enforces safety and sets limits. Watch every step on the right."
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

run_clicked = st.button("Run agent ▶", type="primary")
if run_clicked and not task.strip():
    st.warning("Type a task or pick an example first.")
elif run_clicked:
    stats = RunStats()
    left, right = st.columns([1, 1])
    with right:
        st.subheader("🔍 Harness trace")
        trace_box = st.container()
    with left:
        st.subheader("💬 Answer")
        answer_box = st.empty()
        answer_box.info("Agent is working…")

    with trace_box:
        for event in run_agent(make_client(), model_name(), task, ws, config, stats):
            stats.events.append(event)
            label = f"{ICONS[event.kind]} Step {event.step} · {event.title}"
            if event.kind == "answer":
                answer_box.success(event.detail or "(empty answer)")
            elif event.kind in ("stopped", "error"):
                answer_box.error(f"{event.title}. {event.detail}")
            with st.expander(label, expanded=event.kind in ("blocked", "error")):
                st.text(event.detail or "—")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Model calls", stats.model_calls)
    m2.metric("Tool calls", stats.tool_calls)
    m3.metric("Input tokens", f"{stats.input_tokens:,}")
    m4.metric("Output tokens", f"{stats.output_tokens:,}")

    st.session_state.runs.insert(0, (task, config, stats))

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
