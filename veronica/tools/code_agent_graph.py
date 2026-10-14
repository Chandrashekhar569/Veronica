"""
code_agent_graph.py — LangGraph-Powered Surgical Code Agent for Chanda AI.

Uses LangGraph StateGraph to orchestrate a multi-step coding pipeline:
  1. analyze_file: Reads target file, creates 1-indexed numbered code, pinpoints issues.
  2. generate_edits: Produces precise surgical line replacement proposals (line_start -> line_end).
  3. validate_edits: Programmatically checks line bounds, matches old_code with file content,
     and verifies syntax (AST parse for Python).
  4. refine_edits (loop): If validation fails, feeds exact errors back to LLM to self-correct (up to 3 retries).
  5. finalize_proposal: Formats structured proposal JSON and saves to data/last_proposal.json.

Acts like Claude Code / Codex: surgically modifies ONLY the lines with issues.
"""

import ast
import json
import logging
import os
import threading
from pathlib import Path
from veronica.core.paths import PROJECT_ROOT
from typing import Any, List, Dict, Optional, TypedDict

from langgraph.graph import StateGraph, END
from veronica.core.llm_router import fast_chat

logger = logging.getLogger(__name__)

_PROJECT_DIR = PROJECT_ROOT
_proposal_lock = threading.Lock()


# ---------------------------------------------------------------------------
# State Schema
# ---------------------------------------------------------------------------

class CodeAgentState(TypedDict):
    file_path: str
    task: str
    file_content: str
    numbered_code: str
    total_lines: int
    is_blank: bool
    analysis: str
    changes: List[Dict[str, Any]]
    new_code_full: str  # For blank/new files
    impact_summary: str
    validation_errors: List[str]
    retry_count: int
    final_output: Dict[str, Any]


# ---------------------------------------------------------------------------
# Graph Node Functions
# ---------------------------------------------------------------------------

def analyze_file_node(state: CodeAgentState) -> CodeAgentState:
    """Node 1: Reads file, checks if blank, prepares line-numbered representation, and performs initial diagnostic."""
    file_path = state["file_path"]
    task = state["task"]
    target = Path(file_path).expanduser().resolve()

    if not target.exists() or not target.is_file():
        file_content = ""
        is_blank = True
        total_lines = 0
        numbered_code = ""
    else:
        try:
            file_content = target.read_text(encoding="utf-8", errors="replace")
            is_blank = not file_content.strip()
            lines = file_content.splitlines()
            total_lines = len(lines)
            numbered_lines = [f"{i:>4}: {line}" for i, line in enumerate(lines, 1)]
            numbered_code = "\n".join(numbered_lines)
        except Exception as exc:
            logger.error(f"Error reading file {file_path}: {exc}")
            file_content = ""
            is_blank = True
            total_lines = 0
            numbered_code = ""

    state["file_content"] = file_content
    state["is_blank"] = is_blank
    state["total_lines"] = total_lines
    state["numbered_code"] = numbered_code

    if is_blank:
        system_prompt = (
            "You are an expert software engineer. Analyze the request to write a new file from scratch. "
            "Explain the architecture and key components needed."
        )
        prompt = f"File to create: `{file_path}`\nTask: \"{task}\"\nProvide a brief architectural plan."
    else:
        system_prompt = (
            "You are an expert software engineer specializing in code diagnosis and surgical line-level editing. "
            "Analyze the user's task and existing code. Identify exact line numbers where modifications or bug fixes are required."
        )
        prompt = (
            f"File: `{file_path}` (Total lines: {total_lines})\n"
            f"User Task: \"{task}\"\n\n"
            f"Existing Code:\n```\n{numbered_code}\n```\n\n"
            "Diagnose the issue or missing functionality. Specify exact line numbers that need changes."
        )

    analysis = fast_chat(prompt=prompt, task_type="code", system_prompt=system_prompt)
    state["analysis"] = analysis or "Analyzed file requirement."
    return state


def generate_edits_node(state: CodeAgentState) -> CodeAgentState:
    """Node 2: Generates surgical line-replacement proposals or full code for blank files."""
    file_path = state["file_path"]
    task = state["task"]
    is_blank = state["is_blank"]

    if is_blank:
        system_prompt = (
            "You are an expert software engineer. Output JSON ONLY. Write full clean code for a new file."
        )
        prompt = f"""Create new file at `{file_path}`.
Task: "{task}"
Analysis: {state['analysis']}

Respond with EXACT JSON format:
{{
    "analysis": "{state['analysis'][:200]}",
    "change_type": "new_file",
    "file_path": "{file_path}",
    "new_code": "<FULL and COMPLETE code for the new file>",
    "explanation": "What this code does."
}}"""
    else:
        system_prompt = (
            "You are a surgical code editor (like Codex / Claude Code). "
            "You MUST output JSON ONLY. Only replace the specific lines that need changing. "
            "Do NOT rewrite the whole file — propose precise line ranges (line_start -> line_end)."
        )
        prompt = f"""File: `{file_path}` (Total lines: {state['total_lines']})
Task: "{task}"
Analysis: {state['analysis']}

Code with line numbers:
```
{state['numbered_code']}
```

RULES:
1. Specify line_start and line_end (1-indexed, inclusive) for each change block.
2. old_code MUST EXACTLY MATCH the file content at those lines (WITHOUT line number prefixes).
3. new_code is the replacement code.
4. Keep changes as minimal and surgical as possible.

Respond with EXACT JSON format:
{{
    "analysis": "Brief diagnosis summary",
    "change_type": "modification",
    "file_path": "{file_path}",
    "changes": [
        {{
            "line_start": 10,
            "line_end": 14,
            "old_code": "exact code being replaced",
            "new_code": "new replacement code",
            "what_changes": "explanation of this surgical edit"
        }}
    ],
    "impact_summary": "Summary of overall impact"
}}"""

    raw_resp = fast_chat(prompt=prompt, task_type="code", system_prompt=system_prompt)
    _parse_and_update_state(state, raw_resp)
    return state


def validate_edits_node(state: CodeAgentState) -> CodeAgentState:
    """Node 3: Programmatically verifies line bounds, exact line-content matching, and syntax."""
    errors = []
    if state["is_blank"]:
        if not state.get("new_code_full"):
            errors.append("New file generation returned empty code.")
        state["validation_errors"] = errors
        return state

    file_content = state["file_content"]
    file_lines = file_content.splitlines()
    total_lines = state["total_lines"]
    changes = state.get("changes", [])

    if not changes:
        errors.append("No change proposals generated.")

    for idx, ch in enumerate(changes, 1):
        start = ch.get("line_start")
        end = ch.get("line_end")
        old_code = ch.get("old_code", "")

        # 1. Bounds check
        if not isinstance(start, int) or not isinstance(end, int):
            errors.append(f"Change #{idx}: Invalid line numbers (start={start}, end={end}). Must be integers.")
            continue
        if start < 1 or end > total_lines or start > end:
            errors.append(f"Change #{idx}: Line range [{start}, {end}] out of bounds (file total lines: {total_lines}).")
            continue

        # 2. Line matching check
        actual_slice = file_lines[start - 1 : end]
        actual_text = "\n".join(actual_slice).strip()
        expected_text = old_code.strip()

        if actual_text != expected_text:
            # Allow minor whitespace tolerance comparison
            actual_norm = "".join(actual_text.split())
            expected_norm = "".join(expected_text.split())
            if actual_norm != expected_norm:
                errors.append(
                    f"Change #{idx}: old_code does not match actual lines [{start}-{end}].\n"
                    f"Expected in old_code:\n{old_code}\n"
                    f"Actual in file:\n{'\n'.join(actual_slice)}"
                )

    # 3. Virtual dry-run syntax check if Python file
    if not errors and state["file_path"].endswith(".py"):
        try:
            trial_lines = list(file_lines)
            sorted_changes = sorted(changes, key=lambda x: x.get("line_start", 0), reverse=True)
            for ch in sorted_changes:
                s, e = ch["line_start"], ch["line_end"]
                n_lines = ch.get("new_code", "").splitlines()
                trial_lines[s - 1 : e] = n_lines
            trial_content = "\n".join(trial_lines)
            ast.parse(trial_content)
        except SyntaxError as syn_err:
            errors.append(f"Syntax error introduced by edits at line {syn_err.lineno}: {syn_err.msg}")
        except Exception as exc:
            logger.warning(f"AST check skipped: {exc}")

    state["validation_errors"] = errors
    return state


def refine_edits_node(state: CodeAgentState) -> CodeAgentState:
    """Node 4: Feeds validation errors back to LLM to self-correct line offsets or code."""
    state["retry_count"] = state.get("retry_count", 0) + 1
    errors_str = "\n- ".join(state["validation_errors"])

    system_prompt = (
        "You are a surgical code editor fixing your previous line proposal based on automated validation errors. "
        "Correct line start/end numbers or old_code text to match the file EXACTLY. Respond in JSON ONLY."
    )
    prompt = f"""File: `{state['file_path']}` (Total lines: {state['total_lines']})
Task: "{state['task']}"

Current file code with line numbers:
```
{state['numbered_code']}
```

YOUR PREVIOUS PROPOSAL HAD VALIDATION ERRORS:
- {errors_str}

Please review the numbered code carefully and provide corrected surgical edits.
Respond with EXACT JSON format:
{{
    "analysis": "Corrected diagnosis",
    "change_type": "modification",
    "file_path": "{state['file_path']}",
    "changes": [
        {{
            "line_start": <correct line start>,
            "line_end": <correct line end>,
            "old_code": "<EXACT code at those lines>",
            "new_code": "<replacement code>",
            "what_changes": "<explanation>"
        }}
    ],
    "impact_summary": "Updated impact summary"
}}"""

    raw_resp = fast_chat(prompt=prompt, task_type="code", system_prompt=system_prompt)
    _parse_and_update_state(state, raw_resp)
    return state


def finalize_proposal_node(state: CodeAgentState) -> CodeAgentState:
    """Node 5: Writes data/last_proposal.json and generates user summary."""
    file_path = state["file_path"]

    if state["is_blank"]:
        new_code = state.get("new_code_full", "")
        out = {
            "status": "created_proposal",
            "file_path": file_path,
            "change_type": "new_file",
            "new_code": new_code,
            "analysis": state.get("analysis", ""),
            "summary": f"LangGraph Code Agent generated new file proposal for '{file_path}'.",
        }
        state["final_output"] = out
        return state

    changes = state.get("changes", [])
    validation_errors = state.get("validation_errors", [])

    proposal_data = {
        "analysis": state.get("analysis", ""),
        "change_type": "modification",
        "file_path": file_path,
        "total_lines": state.get("total_lines", 0),
        "changes": changes,
        "impact_summary": state.get("impact_summary", ""),
        "validation_warnings": validation_errors,
    }

    # Save proposal atomically
    with _proposal_lock:
        proposal_path = _PROJECT_DIR / "data" / "last_proposal.json"
        proposal_path.parent.mkdir(parents=True, exist_ok=True)
        proposal_path.write_text(json.dumps(proposal_data, indent=4), encoding="utf-8")

    num_changes = len(changes)
    detail_lines = []
    for ch in changes:
        detail_lines.append(
            f"  Lines {ch.get('line_start', '?')}-{ch.get('line_end', '?')}: {ch.get('what_changes', 'modification')}"
        )
    details = "\n".join(detail_lines) if detail_lines else "  (no edits)"

    warnings_msg = ""
    if validation_errors:
        warnings_msg = f"\nNote: Verification had warnings: {'; '.join(validation_errors)}"

    summary = (
        f"LangGraph Code Agent analyzed '{file_path}' (verified line bounds) and proposed {num_changes} surgical change(s):\n"
        f"{details}\n\n"
        f"Impact: {state.get('impact_summary', 'Review changes before applying.')}{warnings_msg}\n"
        f"Say 'apply' or 'apply proposed changes' to apply changes to the file."
    )

    state["final_output"] = {
        "status": "proposed",
        "file_path": file_path,
        "changes": changes,
        "summary": summary,
        "proposal_data": proposal_data,
    }
    return state


# ---------------------------------------------------------------------------
# Routing Edge
# ---------------------------------------------------------------------------

def should_continue(state: CodeAgentState) -> str:
    """Decides whether to route to refine_edits or finalize_proposal."""
    errors = state.get("validation_errors", [])
    retry_count = state.get("retry_count", 0)

    if not errors:
        return "finalize"
    if retry_count < 3:
        logger.info(f"LangGraph Code Agent: validation failed ({len(errors)} errors), routing to refine_edits (attempt {retry_count + 1})...")
        return "refine"
    logger.warning("LangGraph Code Agent: max retries reached, proceeding to finalize with warnings.")
    return "finalize"


# ---------------------------------------------------------------------------
# Helper: Parse JSON LLM Output
# ---------------------------------------------------------------------------

def _parse_and_update_state(state: CodeAgentState, raw_resp: str):
    """Safely extracts JSON from LLM response markdown blocks and updates state fields."""
    if not raw_resp:
        return

    cleaned = raw_resp.strip()
    if "```json" in cleaned:
        cleaned = cleaned.split("```json", 1)[1].split("```", 1)[0].strip()
    elif cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()

    try:
        data = json.loads(cleaned)
        if "changes" in data:
            state["changes"] = data.get("changes", [])
        if "new_code" in data:
            state["new_code_full"] = data.get("new_code", "")
        if "impact_summary" in data:
            state["impact_summary"] = data.get("impact_summary", "")
        if "analysis" in data and not state.get("analysis"):
            state["analysis"] = data.get("analysis", "")
    except Exception as exc:
        logger.error(f"Failed to parse LLM JSON response: {exc}. Raw: {raw_resp[:200]}...")


# ---------------------------------------------------------------------------
# Construct LangGraph Workflow
# ---------------------------------------------------------------------------

def build_code_agent_graph():
    """Builds and compiles the LangGraph StateGraph for the code agent."""
    workflow = StateGraph(CodeAgentState)

    # Add Nodes
    workflow.add_node("analyze_file", analyze_file_node)
    workflow.add_node("generate_edits", generate_edits_node)
    workflow.add_node("validate_edits", validate_edits_node)
    workflow.add_node("refine_edits", refine_edits_node)
    workflow.add_node("finalize_proposal", finalize_proposal_node)

    # Set Entry Point
    workflow.set_entry_point("analyze_file")

    # Add Edges
    workflow.add_edge("analyze_file", "generate_edits")
    workflow.add_edge("generate_edits", "validate_edits")

    # Conditional Routing from validate_edits
    workflow.add_conditional_edges(
        "validate_edits",
        should_continue,
        {
            "refine": "refine_edits",
            "finalize": "finalize_proposal",
        },
    )

    # Loop back from refine to validate
    workflow.add_edge("refine_edits", "validate_edits")
    workflow.add_edge("finalize_proposal", END)

    return workflow.compile()


_compiled_graph = None


def run_langgraph_code_agent(task: str, file_path: str) -> Dict[str, Any]:
    """
    Main entry point invoked by pc_tools.propose_code_changes.
    Executes the compiled LangGraph workflow.
    """
    global _compiled_graph
    if _compiled_graph is None:
        _compiled_graph = build_code_agent_graph()

    initial_state: CodeAgentState = {
        "file_path": file_path,
        "task": task,
        "file_content": "",
        "numbered_code": "",
        "total_lines": 0,
        "is_blank": False,
        "analysis": "",
        "changes": [],
        "new_code_full": "",
        "impact_summary": "",
        "validation_errors": [],
        "retry_count": 0,
        "final_output": {},
    }

    logger.info(f"Running LangGraph Surgical Code Agent on '{file_path}' with task: '{task}'")
    result_state = _compiled_graph.invoke(initial_state)
    return result_state.get("final_output", {"error": "LangGraph execution produced no output."})
