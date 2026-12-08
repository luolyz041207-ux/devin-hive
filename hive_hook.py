# -*- coding: utf-8 -*-
"""Hive — cross-session cognitive continuity for Devin.

One mind across all your sessions: one authoritative state, many windows.

 UserPromptSubmit  → injects identity anchor + confirmed decisions/commitments/facts
                    each turn; parses explicit owner commands:
                    "hive confirm:" / "hive correct:" / "hive pause" / "hive resume"
                    (Chinese aliases: 蜂巢确认: 蜂巢纠正: 蜂巢暂停 蜂巢恢复)
 PreToolUse        → hard-blocks write/exec tools while paused
 PostCompaction    → re-injects authoritative state after compaction (amnesia cure)
 SessionStart/Stop → audit trail

Storage: state_service.py (SQLite, versioned CAS, idempotency keys).
No network. No telemetry. Your cognition never leaves your disk.
Privacy red line: raw prompt text is NEVER written to the audit log;
only explicit hive commands (which you typed AT the hive) are recorded.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from state_service import StateService, ServiceLost  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "hive-state.db")
AUDIT = os.path.join(HERE, "hive-hook-audit.log")
CONFIG = os.path.join(HERE, "hive-config.json")

DEFAULTS = {
    "scope": "default",
    "scopes": ["default"],
    # Optional identity anchor injected every turn. Set yours in hive-config.json —
    # e.g. a persona name, or "" to disable. Knowledge records are injected regardless.
    "identity": "",
    # Owner display name used in command confirmations.
    "owner": "owner",
}

CMD_PREFIXES = ("hive confirm:", "hive correct:", "蜂巢确认:", "蜂巢纠正:")
CMD_WORDS = ("hive pause", "hive resume", "蜂巢暂停", "蜂巢恢复")


def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, json.JSONDecodeError):
        pass
    # state_service requires confirmed writes to carry a trusted "user:"-prefixed source.
    owner = cfg.get("owner") or "owner"
    if not owner.startswith("user:"):
        owner = "user:" + owner
    cfg["owner"] = owner
    if cfg["scope"] not in cfg.get("scopes", []):
        cfg.setdefault("scopes", ["default"]).append(cfg["scope"])
    return cfg


def audit(rec):
    try:
        with open(AUDIT, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


def out(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def inject(event_name, text):
    out({"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": text}})


def load_state(cfg):
    """Authoritative cognition snapshot. Returns (text, degraded)."""
    scope = cfg["scope"]
    try:
        svc = StateService(DB, scopes=cfg["scopes"])
    except Exception as exc:
        return None, "Hive state service unavailable: %s" % exc
    try:
        lines = []
        pause = svc.pause_state(scope)
        if pause.get("active"):
            lines.append("[HIVE PAUSED v%d] The owner has paused protected actions — you must not "
                         "execute write/external actions. Local preparation is fine; say you are paused."
                         % pause.get("version", 0))
        rows = svc.recall(scope)
        order = {"decision": 0, "commitment": 1, "fact": 2}
        rows.sort(key=lambda r: order.get(r["category"], 3))
        for r in rows:
            payload = json.loads(r["payload"])
            lines.append("[HIVE %s v%d] %s (source %s)" % (
                r["category"].upper(), r["version"], payload.get("text", ""), r["source"]))
        svc.close()
        head = []
        if cfg.get("identity"):
            head.append(cfg["identity"])
        if not lines:
            if head:
                return "\n".join(head) + "\n(Hive: no confirmed cognition records yet)", None
            return None, None
        head.append("Authoritative cognition below — current versions, overriding any older "
                    "values in your context:")
        return "\n".join(head) + "\n" + "\n".join(lines), None
    except ServiceLost:
        return None, "Hive state unreachable — cannot confirm the latest decisions; do not treat cache as current"
    except Exception as exc:
        return None, "Hive read error: %s" % exc


def handle_user_prompt(data):
    cfg = load_config()
    scope = cfg["scope"]
    owner = cfg.get("owner") or "user"
    prompt = data.get("prompt") or ""
    sid = data.get("session_id") or "?"

    # Privacy red line: never audit raw prompt text — only explicit hive commands.
    is_cmd = prompt.lower().startswith(("hive confirm:", "hive correct:")) or \
        prompt.startswith(("蜂巢确认:", "蜂巢纠正:")) or prompt.strip() in CMD_WORDS
    rec = {"at": time.time(), "event": "UserPromptSubmit", "sid": sid}
    if is_cmd:
        rec["hive_cmd"] = prompt[:80]
    audit(rec)

    try:
        svc = StateService(DB, scopes=cfg["scopes"])
    except Exception:
        svc = None

    low = prompt.lower()
    body = None
    cat = None
    for prefix, c in (("hive confirm:fact|", None),):
        pass  # placeholder kept for clarity; parsing below

    if svc and (low.startswith("hive confirm:") or prompt.startswith("蜂巢确认:")):
        body = prompt.split(":", 1)[1].strip()
        parts = [p.strip() for p in body.split("|", 2)]
        if len(parts) == 3 and parts[0] in ("fact", "commitment", "decision"):
            cat, case, text = parts
        else:
            cat, case, text = "fact", "misc", body
        import hashlib
        digest = hashlib.md5(text.encode("utf-8")).hexdigest()[:10]
        recd = svc.confirm_new(case, cat, scope, owner, {"text": text},
                               idem_key="confirm-%s-%s" % (case, digest))
        svc.close()
        inject("UserPromptSubmit", "[HIVE CONFIRMED] %s/%s v%s written to authoritative cognition: %s"
               % (cat, case, recd.get("version", 1), text[:80]))
        return

    if svc and (low.startswith("hive correct:") or prompt.startswith("蜂巢纠正:")):
        body = prompt.split(":", 1)[1].strip()
        parts = [p.strip() for p in body.split("|", 1)]
        if len(parts) == 2:
            case, text = parts
            rows = svc.recall(scope, include_retracted=True)
            target = next((r for r in rows if r["case_id"] == case), None)
            if target:
                svc.update(target["id"], target["version"], payload={"text": text}, source=owner)
                svc.close()
                inject("UserPromptSubmit", "[HIVE CORRECTED] %s new version: %s "
                       "(old value retired from current recall)" % (case, text[:80]))
                return
        svc.close()
        inject("UserPromptSubmit", "[HIVE] correct format: hive correct: <case> | <new content> "
               "(case must already exist)")
        return

    if svc and prompt.strip() in ("hive pause", "蜂巢暂停"):
        st = svc.pause(scope, owner)
        svc.close()
        inject("UserPromptSubmit", "[HIVE PAUSED] Protected actions frozen (v%d) — "
               "tool blocking active in all sessions." % st["version"])
        return

    if svc and prompt.strip() in ("hive resume", "蜂巢恢复"):
        st = svc.resume(scope, owner)
        svc.close()
        inject("UserPromptSubmit", "[HIVE RESUMED] Pause lifted (v%d)." % st["version"])
        return

    text, degraded = load_state(cfg)
    if svc:
        svc.close()
    if text:
        inject("UserPromptSubmit", text)
    elif degraded:
        inject("UserPromptSubmit", "[HIVE WARNING] %s" % degraded)


CLIENT = "devin"  # or "claude" — set via --client flag


def block(client, reason):
    """Emit a blocking decision in the client's native protocol."""
    if client == "claude":
        out({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                    "permissionDecision": "deny",
                                    "permissionDecisionReason": reason}})
    else:
        out({"decision": "block", "reason": reason})


PROTECTED_TOOLS = {
    "exec", "write", "edit", "multiedit", "notebookedit",  # Devin / Claude Code
    "localexec", "localwrite", "localedit", "localmultiedit", "localnotebookedit",
    "bash",
}


def is_protected_tool(tool):
    return tool.lower().replace("_", "") in PROTECTED_TOOLS


def handle_pretool(data, client):
    cfg = load_config()
    tool = data.get("tool_name") or ""
    sid = data.get("session_id") or "?"
    if not is_protected_tool(tool):
        return  # read-only tools pass silently
    try:
        svc = StateService(DB, scopes=cfg["scopes"])
        pause = svc.pause_state(cfg["scope"])
        svc.close()
    except Exception as exc:
        # State unreachable: per design — never approve external actions from cache.
        block(client, "Hive state unreachable (%s): cannot confirm latest decisions; "
              "write actions suspended. Read-only work unaffected." % exc)
        audit({"at": time.time(), "event": "PreToolUse-block-lost", "sid": sid, "tool": tool})
        return
    if pause.get("active"):
        block(client, "HIVE PAUSED (v%s): the owner has frozen protected actions. You may continue "
              "local preparation / read-only work; retry after the owner says 'hive resume'."
              % pause.get("version", 0))
        audit({"at": time.time(), "event": "PreToolUse-block-paused", "sid": sid, "tool": tool})


def handle_post_compaction(data):
    cfg = load_config()
    text, degraded = load_state(cfg)
    audit({"at": time.time(), "event": "PostCompaction", "sid": data.get("session_id")})
    if text:
        inject("PostCompaction", "[HIVE post-compaction re-injection] Your context was just compacted — "
               "below is the authoritative current state. Anything in your summary conflicting "
               "with it is stale:\n" + text)
    elif degraded:
        inject("PostCompaction", "[HIVE WARNING] %s" % degraded)


def main():
    global CLIENT
    if "--client=claude" in sys.argv:
        CLIENT = "claude"
    try:
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    raw = sys.stdin.buffer.read().decode("utf-8", "replace") if not sys.stdin.isatty() else sys.stdin.read()
    try:
        data = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        data = {}
    event = data.get("hook_event_name") or ""
    if event == "UserPromptSubmit":
        handle_user_prompt(data)
    elif event == "PreToolUse":
        handle_pretool(data, CLIENT)
    elif event in ("PostCompaction", "PostCompact"):  # Devin / Claude Code naming
        handle_post_compaction(data)
    elif event in ("SessionStart", "Stop", "SessionEnd"):
        audit({"at": time.time(), "event": event, "sid": data.get("session_id"),
               "keys": sorted(data.keys())})
    sys.exit(0)


if __name__ == "__main__":
    main()
