"""Read a `claude -p --output-format stream-json --verbose` transcript."""
from __future__ import annotations

import json
import re

EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "ApplyPatch"}
DENIAL_MARKERS = ("Operation not permitted", "Refused on this machine", "sandbox", "EPERM")

# An error from the API or the account (not from the agent's work): the only error that can make a
# run an infrastructure failure (driver.classify), and only when the run left no edit.
API_ERROR_KINDS = {"authentication_failed", "billing_error", "rate_limit", "server_error", "overloaded",
                   "api_error", "oauth_error"}
API_ERROR_TEXT = re.compile(
    r"(?i)\bAPI Error\b|\binvalid api key\b|\bOAuth\b|\bauthenticat\w*|please run /login|\bunauthori[sz]ed\b|"
    r"\busage limit\b|\brate[ _-]?limit\w*|\bcredit balance\b|\bbilling\b|\bquota\b|\boverloaded\b|"
    r"\bconnection error\b|\brequest timed out\b|\bECONNRESET\b|\bETIMEDOUT\b|\bfetch failed\b|\bsocket hang up\b")


def events(path: str):
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def summarize(path: str, skill_name: str | None = None) -> dict:
    init, result = None, None
    tool_uses, edits_seen = [], False
    first_edit_index, skill_opened_index = None, None
    usage_by_msg: dict[str, dict] = {}
    tool_errors = 0
    denials = 0
    idx = 0
    api_kinds: list[str] = []
    for ev in events(path):
        t = ev.get("type")
        if t == "system" and ev.get("subtype") == "init" and init is None:
            init = ev
        elif t == "result":
            result = ev
        elif t == "assistant":
            kind = ev.get("error")
            if isinstance(kind, str) and kind in API_ERROR_KINDS:
                api_kinds.append(kind)
            msg = ev.get("message") or {}
            mid = msg.get("id")
            if mid and msg.get("usage"):
                usage_by_msg[mid] = msg["usage"]
            for block in msg.get("content") or []:
                if block.get("type") != "tool_use":
                    continue
                idx += 1
                name = block.get("name")
                inp = block.get("input") or {}
                tool_uses.append({"i": idx, "name": name, "input": inp})
                if name in EDIT_TOOLS and first_edit_index is None:
                    first_edit_index = idx
                    edits_seen = True
                if skill_name and skill_opened_index is None:
                    if name == "Skill" and skill_name in json.dumps(inp):
                        skill_opened_index = idx
                    elif name == "Read" and skill_name in str(inp.get("file_path", "")):
                        skill_opened_index = idx
        elif t == "user":
            for block in (ev.get("message") or {}).get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    content = block.get("content")
                    text = json.dumps(content) if not isinstance(content, str) else content
                    if block.get("is_error"):
                        tool_errors += 1
                    if any(m in text for m in DENIAL_MARKERS):
                        denials += 1
    summed = {"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 0}
    for u in usage_by_msg.values():
        for k in summed:
            summed[k] += int(u.get(k) or 0)
    res_usage = (result or {}).get("usage") or {}
    model_usage = (result or {}).get("modelUsage") or {}
    processed_model = 0
    for mu in model_usage.values():
        processed_model += sum(int(mu.get(k) or 0) for k in ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens"))
    ended_in_error = result is None or bool(result.get("is_error"))
    res_text = "" if result is None or not result.get("is_error") else f"{result.get('subtype') or ''} {result.get('result') or ''}"
    api_error = ended_in_error and (bool(api_kinds) or bool(API_ERROR_TEXT.search(res_text)))
    return {
        "init": None if init is None else {
            "model": init.get("model"),
            "claude_code_version": init.get("claude_code_version"),
            "skills": init.get("skills"),
            "plugins": init.get("plugins"),
            "mcp_servers": init.get("mcp_servers"),
            "tools": init.get("tools"),
            "slash_commands": init.get("slash_commands"),
            "agents": init.get("agents"),
            "memory_paths": init.get("memory_paths"),
            "permissionMode": init.get("permissionMode"),
            "cwd": init.get("cwd"),
        },
        "result": None if result is None else {
            "subtype": result.get("subtype"),
            "is_error": result.get("is_error"),
            "num_turns": result.get("num_turns"),
            "duration_ms": result.get("duration_ms"),
            "total_cost_usd": result.get("total_cost_usd"),
            "usage": res_usage,
            "modelUsage": model_usage,
        },
        "tokens_main_summed": summed,
        "tokens_processed_main": sum(summed.values()),
        "tokens_processed_all_models": processed_model or None,
        "tool_uses": len(tool_uses),
        "first_edit_tool_index": first_edit_index,
        "skill_opened_tool_index": skill_opened_index,
        "skill_opened_before_first_edit": (skill_opened_index is not None and
                                           (first_edit_index is None or skill_opened_index < first_edit_index)),
        "tool_errors": tool_errors,
        "denial_like_results": denials,
        "edited": edits_seen,                 # by an edit tool only; driver.classify decides on the patch and commits
        "api_error": api_error,
        "api_error_detail": (", ".join(sorted(set(api_kinds))) + " " + res_text).strip()[:300] if api_error else None,
    }


def tool_uses(path: str) -> list[dict]:
    out = []
    for ev in events(path):
        if ev.get("type") == "assistant":
            for block in (ev.get("message") or {}).get("content") or []:
                if block.get("type") == "tool_use":
                    out.append({"id": block.get("id"), "name": block.get("name"), "input": block.get("input") or {}})
    return out


def tool_results(path: str) -> dict:
    out = {}
    for ev in events(path):
        if ev.get("type") == "user":
            for block in (ev.get("message") or {}).get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    c = block.get("content")
                    if isinstance(c, list):
                        c = "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
                    out[block.get("tool_use_id")] = {"text": c or "", "is_error": bool(block.get("is_error"))}
    return out


def final_text(path: str) -> str:
    for ev in events(path):
        if ev.get("type") == "result":
            return ev.get("result") or ""
    return ""
