"""
PC / filesystem tools for Chanda AI.

Gives the voice assistant the ability to create folders, write files,
open VS Code, list directories, read files, and run commands.

Code Agent: Uses LangChain ChatOpenRouter with a coding-optimized model.
- On EXISTING files: reviews code, shows exact line numbers & change proposals
- On BLANK files: directly generates complete code
- Always explains what will change BEFORE making changes

All operations are logged and dangerous actions require user confirmation
via the model's conversational flow.
"""

import json
import logging
import os
import re
import subprocess
import threading
from pathlib import Path
from veronica.core.paths import PROJECT_ROOT, ENV_FILE
from typing import Any

from langchain_core.tools import tool

logger = logging.getLogger(__name__)

# Default workspace — the user's home directory
DEFAULT_WORKSPACE = Path.home()

# ---------------------------------------------------------------------------
#  Environment & LangChain LLM
# ---------------------------------------------------------------------------

_PROJECT_DIR = PROJECT_ROOT
_ENV_LOADED = False
_DATA_DIR = _PROJECT_DIR / "data"
_DATA_DIR.mkdir(parents=True, exist_ok=True)


def _ensure_env():
    """Make sure .env is loaded."""
    global _ENV_LOADED
    if not _ENV_LOADED:
        env_path = ENV_FILE
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    key, val = line.split("=", 1)
                    key, val = key.strip(), val.strip().strip("'\"")
                    if key and key not in os.environ:
                        os.environ[key] = val
        _ENV_LOADED = True


_code_llm = None


def _get_code_llm():
    """Return a cached ChatOpenRouter instance optimised for coding tasks."""
    global _code_llm
    if _code_llm is not None:
        return _code_llm

    _ensure_env()
    from langchain_nvidia_ai_endpoints import ChatNVIDIA

    api_key = os.environ.get("NVIDIA_API_KEY", "")
    if not api_key:
        raise RuntimeError("NVIDIA_API_KEY not set in .env")

    # Backup after fast_chat (which tries GLM-5.3 Flash first): previous, proven model
    _code_llm = ChatNVIDIA(
        api_key=api_key,
        model=os.getenv("CODE_AGENT_MODEL", "nvidia/nemotron-3-ultra-550b-a55b"),
        temperature=0.0,
        timeout=60,  # Add timeout
    )
    logger.info("Created ChatNVIDIA for code agent (%s)", _code_llm.model)
    return _code_llm


def _generate_code_completion(
    prompt: str,
    system_prompt: str = "",
    max_tokens: int = 4096,
    temperature: float = 0.2,
) -> str:
    """
    Generate code using direct NVIDIA NIM Nemotron model via llm_router.
    Falls back to OpenRouter if NVIDIA fails.
    """
    try:
        from veronica.core.llm_router import fast_chat
        response = fast_chat(
            prompt=prompt,
            task_type="code",
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        if response and not response.startswith("[Error"):
            return response
    except Exception as exc:
        logger.warning("NVIDIA code generation failed, trying OpenRouter: %s", exc)

    # Fallback to OpenRouter
    try:
        llm = _get_code_llm()
        from langchain_core.messages import HumanMessage, SystemMessage
        messages = []
        if system_prompt:
            messages.append(SystemMessage(content=system_prompt))
        messages.append(HumanMessage(content=prompt))
        response = llm.invoke(messages)
        return response.content.strip()
    except Exception as exc:
        logger.exception("Code generation failed")
        return f"[Generation error: {exc}]"


_proposal_lock = threading.Lock()

# ---------------------------------------------------------------------------
# Code Agent — smart file analysis with line-level change proposals
# ---------------------------------------------------------------------------

@tool("run_code_agent")
def propose_code_changes(file_path: str, task: str) -> dict[str, Any]:
    """
    Smart code agent that analyzes files and proposes changes. For EXISTING files: reviews code, shows exact line numbers where changes happen, displays old code vs new code, and explains what will change — so user can inspect before approving. For NEW/BLANK files: generates complete code directly. ALWAYS present the proposal to the user and wait for approval before applying changes.
    """
    try:
        from veronica.tools.code_agent_graph import run_langgraph_code_agent
        result = run_langgraph_code_agent(task=task, file_path=file_path)
        if result and "summary" in result:
            return result
    except Exception as exc:
        logger.exception("LangGraph Code Agent encountered an error; falling back to direct LLM code generation")

    # Fallback to direct file read & proposal logic if LangGraph graph fails
    file_content_data = read_file(file_path)
    if "error" in file_content_data:
        file_content = ""
        is_blank_file = True
    else:
        file_content = file_content_data.get("content", "")
        is_blank_file = not file_content.strip()

    if is_blank_file:
        system_prompt = (
            "You are an expert software engineer. Write new code for a blank file. Respond in JSON format ONLY."
        )
        prompt = f"File: `{file_path}`\nTask: \"{task}\"\nGenerate full code."
    else:
        numbered_lines = [f"{i:>4}: {line}" for i, line in enumerate(file_content.splitlines(), 1)]
        numbered_code = "\n".join(numbered_lines)
        system_prompt = (
            "You are an expert software engineer. Identify exact line numbers where changes happen (line_start, line_end). "
            "Respond in JSON format ONLY."
        )
        prompt = f"File: `{file_path}`\nTask: \"{task}\"\nCode:\n{numbered_code}"

    raw_proposal = _generate_code_completion(prompt=prompt, system_prompt=system_prompt)
    try:
        cleaned = raw_proposal.strip().strip("`").replace("json\n", "", 1)
        parsed_json = json.loads(cleaned)
        with _proposal_lock:
            proposal_path = _PROJECT_DIR / "data" / "last_proposal.json"
            proposal_path.parent.mkdir(parents=True, exist_ok=True)
            proposal_path.write_text(json.dumps(parsed_json, indent=4), encoding="utf-8")
        parsed_json["summary"] = f"Code agent proposed changes for '{file_path}'."
        return parsed_json
    except Exception as e:
        return {"error": f"Failed to parse code proposal: {e}", "raw_response": raw_proposal}


# ---------------------------------------------------------------------------
# File & Folder operations
# ---------------------------------------------------------------------------

@tool
def create_folder(path: str) -> dict[str, Any]:
    """Create a new folder (directory) on the user's PC. Creates parent folders automatically if needed."""
    try:
        target = Path(path).expanduser().resolve()
        target.mkdir(parents=True, exist_ok=True)
        return {
            "status": "created",
            "path": str(target),
            "summary": f"Folder created: {target}",
        }
    except Exception as exc:
        logger.exception("create_folder failed")
        return {"error": str(exc)}


@tool
def create_file(path: str, content: str = "") -> dict[str, Any]:
    """Create or overwrite a file on the user's PC with specified content. Use for writing code, text, config files, etc. Parent folders are created automatically."""
    try:
        target = Path(path).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        lines = content.count("\n") + (1 if content else 0)
        return {
            "status": "created",
            "path": str(target),
            "size_bytes": target.stat().st_size,
            "lines": lines,
            "summary": f"File created: {target} ({lines} lines)",
        }
    except Exception as exc:
        logger.exception("create_file failed")
        return {"error": str(exc)}


@tool
def read_file(path: str) -> dict[str, Any]:
    """Read and return the contents of a file from the user's PC. Use to check existing code, configs, or text files."""
    try:
        target = Path(path).expanduser().resolve()
        if not target.exists():
            return {"error": f"File not found: {target}"}
        if not target.is_file():
            return {"error": f"Not a file: {target}"}
        # Limit to 5000 chars for voice context
        content = target.read_text(encoding="utf-8", errors="replace")
        truncated = len(content) > 5000
        if truncated:
            content = content[:5000] + "\n... [truncated]"
        return {
            "path": str(target),
            "content": content,
            "size_bytes": target.stat().st_size,
            "truncated": truncated,
        }
    except Exception as exc:
        logger.exception("read_file failed")
        return {"error": str(exc)}


@tool
def list_directory(path: str = ".") -> dict[str, Any]:
    """List all files and folders inside a directory on the user's PC. Use to explore the file system or check project structure."""
    try:
        target = Path(path).expanduser().resolve()
        if not target.exists():
            return {"error": f"Directory not found: {target}"}
        if not target.is_dir():
            return {"error": f"Not a directory: {target}"}

        items = []
        for item in sorted(target.iterdir()):
            entry = {
                "name": item.name,
                "type": "folder" if item.is_dir() else "file",
            }
            if item.is_file():
                entry["size_bytes"] = item.stat().st_size
            items.append(entry)

        return {
            "path": str(target),
            "count": len(items),
            "items": items[:50],  # Limit for voice context
            "summary": f"{len(items)} item(s) in {target.name}/",
        }
    except Exception as exc:
        logger.exception("list_directory failed")
        return {"error": str(exc)}


@tool
def delete_file(path: str) -> dict[str, Any]:
    """Delete a file or empty folder on the user's PC. Ask for confirmation before using this."""
    try:
        target = Path(path).expanduser().resolve()
        if not target.exists():
            return {"error": f"Not found: {target}"}
        if target.is_file():
            target.unlink()
            return {"status": "deleted", "path": str(target), "summary": f"Deleted file: {target.name}"}
        elif target.is_dir():
            target.rmdir()  # Only works on empty dirs — safe
            return {"status": "deleted", "path": str(target), "summary": f"Deleted empty folder: {target.name}"}
        return {"error": f"Cannot delete: {target}"}
    except OSError as exc:
        if "not empty" in str(exc).lower() or "directory is not empty" in str(exc).lower():
            return {"error": "Folder is not empty. Cannot delete non-empty folders for safety."}
        return {"error": str(exc)}
    except Exception as exc:
        logger.exception("delete_file failed")
        return {"error": str(exc)}


@tool
def apply_proposed_changes(file_path: str) -> dict[str, Any]:
    """Apply the last proposed changes (generated by run_code_agent) to the file. Use this tool when the user confirms and says 'yes', 'apply it', or 'write the changes'."""
    try:
        with _proposal_lock:
            proposal_path = _PROJECT_DIR / "data" / "last_proposal.json"
            if not proposal_path.exists():
                return {"error": "No pending code proposal found. Run 'run_code_agent' first."}
                
            proposal = json.loads(proposal_path.read_text(encoding="utf-8"))
            
            # Verify it's for the same file
            prop_file = proposal.get("file_path", "")
            target_path = Path(file_path).expanduser().resolve()
            prop_path = Path(prop_file).expanduser().resolve()
            
            if target_path != prop_path:
                return {
                    "error": f"Proposed changes are for '{prop_file}', but you requested to apply them to '{file_path}'."
                }
                
            changes = proposal.get("changes", [])
            if not changes:
                return {"summary": "No changes to apply."}
                
            # Apply changes
            lines = target_path.read_text(encoding="utf-8").splitlines()
            sorted_changes = sorted(changes, key=lambda x: x.get("line_start", 0), reverse=True)
            
            for ch in sorted_changes:
                start = ch.get("line_start")
                end = ch.get("line_end")
                new_code = ch.get("new_code", "")
                
                if start is None or end is None:
                    continue
                    
                new_lines = new_code.splitlines()
                lines[start - 1:end] = new_lines
                
            target_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            
            # Delete proposal file after applying so it's not applied twice
            proposal_path.unlink(missing_ok=True)
            
        return {
            "status": "applied",
            "summary": f"Successfully applied changes to {file_path}.",
        }
    except Exception as exc:
        logger.exception("apply_proposed_changes failed")
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# VS Code
# ---------------------------------------------------------------------------

@tool
def open_vscode(path: str = ".") -> dict[str, Any]:
    """Open VS Code, optionally at a specific file or folder."""
    try:
        target = Path(path).expanduser().resolve()
        subprocess.Popen(
            ["code", str(target)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=True,
        )
        kind = "file" if target.is_file() else "folder"
        return {
            "status": "opened",
            "path": str(target),
            "summary": f"Opened VS Code with {kind}: {target.name}",
        }
    except FileNotFoundError:
        return {"error": "VS Code ('code' command) not found. Make sure it's installed and in PATH."}
    except Exception as exc:
        logger.exception("open_vscode failed")
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# Run commands & Windows Control
# ---------------------------------------------------------------------------

DANGEROUS_COMMANDS = [
    "format ", "diskpart", "wbadmin", "vssadmin", "bcdedit",
    "dd if=", "mkfs", "fdisk", "shutdown", "reboot",
    "taskkill /f /im explorer", "reg delete", "reg add", "powershell -ep bypass",
    "wmic ", "schtasks /delete", "net user", "net localgroup",
]

# Regex rules for commands whose danger does not depend on flag order or
# spacing. Literal substring matching (the DANGEROUS_COMMANDS list) cannot
# express these: "del /s" misses "del /q /s", and "rm -rf" misses "rm -fr".
_DANGEROUS_PATTERNS = [
    # Recursive Windows delete — any flag order.
    r"\bdel\b(?=[^&|;]*\s/s\b)",
    r"\b(rmdir|rd)\b(?=[^&|;]*\s/s\b)",
    # Recursive+forced POSIX delete — -rf, -fr, or separate -r and -f.
    r"\brm\b(?=[^&|;]*\s-[a-z]*r[a-z]*f)",
    r"\brm\b(?=[^&|;]*\s-[a-z]*f[a-z]*r)",
    r"\brm\b(?=[^&|;]*\s-[a-z]*r\b)(?=[^&|;]*\s-[a-z]*f\b)",
    # Writing to device files.
    r">\s*/dev/",
    # Downloader piped into a shell, with any URL/flags in between.
    r"\b(curl|wget|iwr|invoke-webrequest)\b[^|]*\|\s*(sudo\s+)?(sh|bash|zsh|pwsh|powershell)\b",
    # Encoded PowerShell commands (-enc / -encodedcommand).
    r"powershell[^&|;]*\s-e(nc|ncodedcommand)?\b",
]

_DANGEROUS_RE = [re.compile(p) for p in _DANGEROUS_PATTERNS]


def _is_safe(cmd: str) -> bool:
    """
    Check if a command is safe to execute.

    Matching is done against a whitespace-normalised, lower-cased form of the
    command so that extra spacing cannot be used to slip past the rules.
    """
    # Collapse runs of whitespace so "rm  -rf" cannot evade "rm -rf".
    normalised = re.sub(r"\s+", " ", cmd.lower()).strip()

    for dang in DANGEROUS_COMMANDS:
        if dang in normalised:
            return False

    for pattern in _DANGEROUS_RE:
        if pattern.search(normalised):
            return False

    return True

@tool
def run_command(command: str, cwd: str = ".") -> dict[str, Any]:
    """
    Run a shell command on the user's PC and return its output.
    Timeout after 30 seconds to prevent hanging.
    """
    try:
        if not _is_safe(command):
            return {"error": f"Security Block: Command '{command}' contains dangerous keywords and was blocked."}
            
        work_dir = Path(cwd).expanduser().resolve()
        if not work_dir.is_dir():
            work_dir = Path.home()

        result = subprocess.run(
            command,
            shell=True,
            cwd=str(work_dir),
            capture_output=True,
            text=True,
            timeout=30,
            encoding="utf-8",
            errors="replace",
        )

        stdout = result.stdout.strip()
        stderr = result.stderr.strip()

        # Truncate long output for voice
        if len(stdout) > 3000:
            stdout = stdout[:3000] + "\n... [output truncated]"
        if len(stderr) > 1000:
            stderr = stderr[:1000] + "\n... [error truncated]"

        return {
            "command": command,
            "cwd": str(work_dir),
            "exit_code": result.returncode,
            "stdout": stdout,
            "stderr": stderr,
            "success": result.returncode == 0,
            "summary": f"Command {'succeeded' if result.returncode == 0 else 'failed'} (exit code {result.returncode})",
        }
    except subprocess.TimeoutExpired:
        return {"error": f"Command timed out after 30 seconds: {command}"}
    except Exception as exc:
        logger.exception("run_command failed")
        return {"error": str(exc)}


@tool
def run_background_command(command: str, cwd: str = ".") -> dict[str, Any]:
    """
    Run a long-running command in a detached, visible CMD window that stays open.
    Use for dev servers, compiling, or tasks that take longer than 30s.
    """
    try:
        if not _is_safe(command):
            return {"error": f"Security Block: Command '{command}' contains dangerous keywords and was blocked."}
            
        work_dir = Path(cwd).expanduser().resolve()
        if not work_dir.is_dir():
            work_dir = Path.home()

        # Opens a new window that stays open (/k)
        full_cmd = f'start "Veronica Task" cmd /k "{command}"'
        subprocess.Popen(full_cmd, shell=True, cwd=str(work_dir))
        
        return {
            "status": "launched",
            "summary": f"Launched command in a new visible background window: {command}"
        }
    except Exception as exc:
        logger.exception("run_background_command failed")
        return {"error": str(exc)}


# An application name or path. Deliberately excludes every cmd.exe
# metacharacter (& | < > ^ " ' ( ) % !) so a name cannot break out of the
# quoted `start` argument and append a second command.
_SAFE_APP_NAME = re.compile(r"^[A-Za-z0-9 ._\-+\\/:]+$")


@tool
def open_app(app_name: str) -> dict[str, Any]:
    """Open a Windows application natively."""
    try:
        name = app_name.strip()
        if not name or not _SAFE_APP_NAME.match(name):
            # Without this check the name is interpolated straight into a
            # shell command, so `foo" & <anything> & "` would execute.
            return {
                "error": f"Security Block: '{app_name}' is not a valid application name.",
                "summary": f"I can't open '{app_name}' — that name contains unsupported characters.",
            }

        # Use Windows 'start' to open the app (e.g. 'start chrome')
        subprocess.Popen(f'start "" "{name}"', shell=True)
        return {"status": "launched", "summary": f"Attempted to open application: {name}."}
    except Exception as exc:
        logger.exception("open_app failed")
        return {"error": str(exc)}


@tool
def close_app(app_name: str, force: bool = False) -> dict[str, Any]:
    """Close a running Windows application by its name or window title."""
    try:
        # NOTE: no shell=True here. On Windows a list plus shell=True is still
        # routed through cmd.exe, which re-parses the interpolated app_name and
        # makes `close_app("x & whoami")` run a second command. Passing the
        # list directly execs taskkill with the name as a single argv entry.
        cmd = ["taskkill", "/IM", f"{app_name}.exe"]
        if force:
            cmd.append("/F")
        result = subprocess.run(cmd, capture_output=True, text=True)

        if result.returncode != 0:
            # Fallback to window title match if process name fails
            cmd2 = ["taskkill", "/FI", f"WINDOWTITLE eq *{app_name}*"]
            if force:
                cmd2.append("/F")
            result2 = subprocess.run(cmd2, capture_output=True, text=True)
            if result2.returncode == 0:
                return {"status": "closed", "summary": f"Closed window matching title '{app_name}'."}
                
            return {"error": f"Could not close app '{app_name}': {result.stderr.strip() or result2.stderr.strip()}"}
            
        return {"status": "closed", "summary": f"Successfully closed application {app_name}."}
    except Exception as exc:
        logger.exception("close_app failed")
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# LangChain tools
# ---------------------------------------------------------------------------

PC_LANGCHAIN_TOOLS = [
    create_folder,
    create_file,
    read_file,
    list_directory,
    delete_file,
    open_vscode,
    run_command,
    run_background_command,
    open_app,
    close_app,
    propose_code_changes,
    apply_proposed_changes
]


def get_pc_tools() -> list[dict]:
    """Return the tools list ready to merge into LiveConnectConfig."""
    from veronica.core.langchain_bridge import get_gemini_tools_from_langchain
    return get_gemini_tools_from_langchain(PC_LANGCHAIN_TOOLS)


def execute_pc_function(name: str, args: dict) -> dict[str, Any]:
    """Dispatch a function call to the right PC tool handler."""
    for t in PC_LANGCHAIN_TOOLS:
        if t.name == name:
            try:
                return t.invoke(args)
            except Exception as exc:
                return {"error": f"Invalid arguments or execution failed for {name}: {exc}"}
    return {"error": f"Unknown PC function: {name}"}
