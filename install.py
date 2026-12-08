# -*- coding: utf-8 -*-
"""Hive installer — registers lifecycle hooks into Devin's user config.
Backs up the existing config before merging. Idempotent: safe to re-run.
Usage:  python install.py
"""
import json, os, shutil, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
DEVIN_CFG = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "devin", "config.json")
CLAUDE_CFG = os.path.join(os.path.expanduser("~"), ".claude", "settings.json")
EVENTS_DEVIN = {
    "UserPromptSubmit": None,
    "SessionStart": None,
    "PreToolUse": "exec|write|edit|multiedit|notebook_edit",
    "PostCompaction": None,
}
EVENTS_CLAUDE = {
    "UserPromptSubmit": None,
    "SessionStart": None,
    "PreToolUse": "Bash|Write|Edit|MultiEdit|NotebookEdit",
    "PostCompact": None,
}

def main():
    claude = "--claude" in sys.argv
    CFG_PATH = CLAUDE_CFG if claude else DEVIN_CFG
    EVENTS = EVENTS_CLAUDE if claude else EVENTS_DEVIN
    hook_cmd = "python " + os.path.join(HERE, "hive_hook.py").replace(os.sep, "/")
    if claude:
        hook_cmd += " --client=claude"
        os.makedirs(os.path.dirname(CFG_PATH), exist_ok=True)
    marker = "hive_hook.py"
    cfg = {}
    if os.path.exists(CFG_PATH):
        with open(CFG_PATH, encoding="utf-8") as f:
            try:
                cfg = json.load(f)
            except json.JSONDecodeError:
                print("ERROR: existing config.json is not valid JSON; aborting without changes.")
                sys.exit(1)
        backup = CFG_PATH + ".bak-hive-" + time.strftime("%Y%m%d%H%M%S")
        shutil.copy2(CFG_PATH, backup)
        print("backup written:", backup)
    hooks = cfg.setdefault("hooks", {})
    added, skipped = [], []
    for event, matcher in EVENTS.items():
        arr = hooks.setdefault(event, [])
        if any(marker in h.get("command", "") for entry in arr for h in entry.get("hooks", [])):
            skipped.append(event)
            continue
        entry = {"hooks": [{"type": "command", "command": hook_cmd, "timeout": 8}]}
        if matcher:
            entry["matcher"] = matcher
        arr.append(entry)
        added.append(event)
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    print("hooks registered:", ", ".join(added) or "none")
    if skipped:
        print("already present, skipped:", ", ".join(skipped))
    print()
    print("Done. Hooks take effect in NEW Devin sessions (existing ones keep their startup config).")
    print("Try it: open a new session and type:  hive confirm: fact|test|Hive is alive")
    print("Then open another new session and ask:  what did I confirm about test?")
    print("Uninstall anytime: python uninstall.py" + (" --claude" if claude else ""))

if __name__ == "__main__":
    main()
