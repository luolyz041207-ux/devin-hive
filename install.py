# -*- coding: utf-8 -*-
"""Hive installer — registers lifecycle hooks into Devin's user config.
Backs up the existing config before merging. Idempotent: safe to re-run.
Usage:  python install.py
"""
import json, os, shlex, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
if os.name == "nt":
    DEVIN_BASE = os.environ.get("APPDATA", os.path.expanduser("~"))
else:
    DEVIN_BASE = os.path.join(os.path.expanduser("~"), ".config")
DEVIN_CFG = os.path.join(DEVIN_BASE, "devin", "config.json")
CLAUDE_CFG = os.path.join(os.path.expanduser("~"), ".claude", "settings.json")
EVENTS_DEVIN = {
    "UserPromptSubmit": None,
    "SessionStart": None,
    "PreToolUse": "^(exec|write|edit|multi_edit|multiedit|notebook_edit|local_exec|local_write|local_edit|local_multi_edit|local_multiedit|local_notebook_edit)$",
    "PostCompaction": None,
}
EVENTS_CLAUDE = {
    "UserPromptSubmit": None,
    "SessionStart": None,
    "PreToolUse": "Bash|Write|Edit|MultiEdit|NotebookEdit",
    "PostCompact": None,
}

def shell_quote(value):
    if os.name == "nt":
        return subprocess.list2cmdline([value])
    return shlex.quote(value)


def command_runs_hive_hook(command):
    try:
        parts = shlex.split(command, posix=(os.name != "nt"))
    except ValueError:
        return False
    for index, part in enumerate(parts):
        normalized = part.strip("\"'").replace("\\", "/").rstrip("/")
        if normalized != "hive_hook.py" and not normalized.endswith("/hive_hook.py"):
            continue
        trailing_args = parts[index + 1:]
        if trailing_args not in ([], ["--client=claude"]):
            continue
        if index == 0:
            return True
        launcher = os.path.basename(parts[0].strip("\"'")).lower()
        interpreter_args = parts[1:index]
        if "python" in launcher and all(arg.startswith("-") for arg in interpreter_args):
            return True

    # Legacy installs may contain an unquoted absolute path with spaces, which shlex
    # splits into pieces. Only accept path-like script arguments here so unrelated
    # commands like `python other.py hive_hook.py` are still left untouched.
    legacy = command.strip()
    suffix = " --client=claude"
    if legacy.lower().endswith(suffix):
        legacy = legacy[:-len(suffix)].rstrip()
    try:
        launcher, script = legacy.split(None, 1)
    except ValueError:
        return False
    launcher = os.path.basename(launcher.strip("\"'")).lower()
    script = script.strip()
    if "python" not in launcher or " --" in script or not script.lower().endswith("hive_hook.py"):
        return False
    first_segment = script.split(None, 1)[0].strip("\"'")
    if "/" not in first_segment and "\\" not in first_segment:
        return False
    script_path = script.strip("\"'")
    if os.path.isfile(script_path):
        return True
    normalized_path = script_path.replace("\\", "/").lower()
    return normalized_path.endswith("/devin-hive/hive_hook.py")


def main():
    claude = "--claude" in sys.argv
    CFG_PATH = CLAUDE_CFG if claude else DEVIN_CFG
    EVENTS = EVENTS_CLAUDE if claude else EVENTS_DEVIN
    hook_cmd = shell_quote(sys.executable) + " " + shell_quote(os.path.join(HERE, "hive_hook.py").replace(os.sep, "/"))
    os.makedirs(os.path.dirname(CFG_PATH), exist_ok=True)
    if claude:
        hook_cmd += " --client=claude"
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
    added, skipped, updated = [], [], []
    for event, matcher in EVENTS.items():
        arr = hooks.setdefault(event, [])
        existing = [
            h for entry in arr for h in entry.get("hooks", [])
            if command_runs_hive_hook(h.get("command", ""))
        ]
        if existing:
            changed = False
            for h in existing:
                if h.get("type") != "command" or h.get("command") != hook_cmd or h.get("timeout") != 8:
                    h["type"] = "command"
                    h["command"] = hook_cmd
                    h["timeout"] = 8
                    changed = True
            for entry in arr:
                entry_hooks = entry.get("hooks", [])
                sole_hive_hook = len(entry_hooks) == 1 and command_runs_hive_hook(entry_hooks[0].get("command", ""))
                if not sole_hive_hook:
                    continue
                if matcher:
                    if entry.get("matcher") != matcher:
                        entry["matcher"] = matcher
                        changed = True
                elif "matcher" in entry:
                    del entry["matcher"]
                    changed = True
            (updated if changed else skipped).append(event)
            continue
        entry = {"hooks": [{"type": "command", "command": hook_cmd, "timeout": 8}]}
        if matcher:
            entry["matcher"] = matcher
        arr.append(entry)
        added.append(event)
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    print("hooks registered:", ", ".join(added) or "none")
    if updated:
        print("existing hooks updated:", ", ".join(updated))
    if skipped:
        print("already present, skipped:", ", ".join(skipped))
    print()
    print("Done. Hooks take effect in NEW Devin sessions (existing ones keep their startup config).")
    print("Try it: open a new session and type:  hive confirm: fact|test|Hive is alive")
    print("Then open another new session and ask:  what did I confirm about test?")
    print("Uninstall anytime: python uninstall.py" + (" --claude" if claude else ""))

if __name__ == "__main__":
    main()
