"""Tools the model is allowed to use.

Each tool has two parts:
  1. A *definition* (name, description, input schema) that we send to Claude,
     so it knows the tool exists and how to call it.
  2. A *Python function* that the harness runs when Claude asks for the tool.

The model never runs code itself. It only *asks*; the harness decides.
"""

import ast
import io
import operator

import pandas as pd

from harness.workspace import Workspace

MAX_OUTPUT_CHARS = 8000  # keep tool results small so the context doesn't overflow

# Tools that change things. The safety switch in the harness blocks these.
DANGEROUS_TOOLS = {"delete_file"}

TOOL_DEFINITIONS = [
    {
        "name": "list_files",
        "description": "List the files available in the workspace, with their sizes.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "read_file",
        "description": (
            "Read the text of a workspace file. Long files are cut off, so for "
            "CSV files prefer csv_summary and csv_query."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"filename": {"type": "string", "description": "e.g. notes.txt"}},
            "required": ["filename"],
        },
    },
    {
        "name": "csv_summary",
        "description": (
            "Describe a CSV file: row count, column names and types, the first rows, "
            "and basic statistics for numeric columns."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"filename": {"type": "string"}},
            "required": ["filename"],
        },
    },
    {
        "name": "csv_query",
        "description": (
            "Aggregate a CSV column. Optionally keep only rows where filter_column "
            "equals filter_value, and optionally group by a column. "
            "Example: total revenue per region -> column='revenue', operation='sum', "
            "group_by='region'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string"},
                "column": {"type": "string", "description": "Column to aggregate."},
                "operation": {
                    "type": "string",
                    "enum": ["sum", "mean", "min", "max", "count", "median"],
                },
                "group_by": {"type": "string", "description": "Optional column to group by."},
                "filter_column": {"type": "string", "description": "Optional column to filter on."},
                "filter_value": {"type": "string", "description": "Value the filter column must equal."},
            },
            "required": ["filename", "column", "operation"],
        },
    },
    {
        "name": "calculator",
        "description": (
            "Evaluate an arithmetic expression exactly, e.g. '0.15 * 48200' or "
            "'(120 - 95) / 95 * 100'. Supports + - * / ** % and parentheses."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"expression": {"type": "string"}},
            "required": ["expression"],
        },
    },
    {
        "name": "delete_file",
        "description": "Delete a file from the workspace.",
        "input_schema": {
            "type": "object",
            "properties": {"filename": {"type": "string"}},
            "required": ["filename"],
        },
    },
]


# ---------------------------------------------------------------- calculator
# A tiny safe calculator. We never use Python's eval() on model output,
# because that would let the model run any code on our server.
_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _safe_eval(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
        left, right = _safe_eval(node.left), _safe_eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("Exponent too large.")
        return _OPERATORS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPERATORS:
        return _OPERATORS[type(node.op)](_safe_eval(node.operand))
    raise ValueError("Only numbers and + - * / ** % ( ) are allowed.")


def calculator(expression: str) -> str:
    result = _safe_eval(ast.parse(expression, mode="eval"))
    if isinstance(result, float) and result.is_integer():
        result = int(result)
    return str(result)


# ---------------------------------------------------------------- CSV helpers
def _load_csv(ws: Workspace, filename: str) -> pd.DataFrame:
    return pd.read_csv(io.StringIO(ws.get_text(filename)))


def _check_column(df: pd.DataFrame, column: str) -> None:
    if column not in df.columns:
        raise ValueError(f"No column '{column}'. Columns are: {', '.join(df.columns)}")


def csv_summary(ws: Workspace, filename: str) -> str:
    df = _load_csv(ws, filename)
    parts = [
        f"Rows: {len(df)}",
        "Columns: " + ", ".join(f"{c} ({t})" for c, t in df.dtypes.astype(str).items()),
        "First rows:\n" + df.head(5).to_string(index=False),
    ]
    numeric = df.select_dtypes("number")
    if not numeric.empty:
        parts.append("Numeric statistics:\n" + numeric.describe().round(2).to_string())
    return "\n\n".join(parts)


def csv_query(
    ws: Workspace,
    filename: str,
    column: str,
    operation: str,
    group_by: str | None = None,
    filter_column: str | None = None,
    filter_value: str | None = None,
) -> str:
    df = _load_csv(ws, filename)
    _check_column(df, column)
    if filter_column:
        _check_column(df, filter_column)
        df = df[df[filter_column].astype(str) == str(filter_value)]
        if df.empty:
            return f"No rows where {filter_column} == {filter_value!r}."
    if operation not in {"sum", "mean", "min", "max", "count", "median"}:
        raise ValueError(f"Unknown operation '{operation}'.")
    if group_by:
        _check_column(df, group_by)
        result = df.groupby(group_by)[column].agg(operation)
        return result.round(2).to_string()
    return str(round(df[column].agg(operation), 2))


# ---------------------------------------------------------------- dispatcher
def run_tool(ws: Workspace, name: str, args: dict) -> str:
    """Run one tool and return its text result. Raises on errors."""
    if name == "list_files":
        return "\n".join(f"{n} ({len(b):,} bytes)" for n, b in ws.files.items()) or "(no files)"
    if name == "read_file":
        text = ws.get_text(args["filename"])
        if len(text) > MAX_OUTPUT_CHARS:
            text = text[:MAX_OUTPUT_CHARS] + f"\n... [cut off, {len(text):,} characters total]"
        return text
    if name == "csv_summary":
        return csv_summary(ws, args["filename"])
    if name == "csv_query":
        return csv_query(ws, **args)
    if name == "calculator":
        return calculator(args["expression"])
    if name == "delete_file":
        ws.remove(args["filename"])
        return f"Deleted {args['filename']}."
    raise ValueError(f"Unknown tool '{name}'.")
