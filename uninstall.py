# -*- coding: utf-8 -*-
"""Hive uninstaller — removes hive hooks from Devin's user config.
Usage:  python uninstall.py [--purge]
  --purge also deletes hive-state.db, audit log and hive-config.json in this folder.
"""
import json, os, shutil, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
if os.name == "nt":
    DEVIN_BASE = os.environ.get("APPDATA", os.path.expanduser("~"))
else:
    DEVIN_BASE = os.path.join(os.path.expanduser("~"), ".config")
DEVIN_CFG = os.path.join(DEVIN_BASE, "devin", "config.json")
CLAUDE_CFG = os.path.join(os.path.expanduser("~"), ".claude", "settings.json")

def main():
    CFG_PATH = CLAUDE_CFG if "--claude" in sys.argv else DEVIN_CFG
    marker = "hive_hook.py"
    if not os.path.exists(CFG_PATH):
        print("no config found — nothing to do")
    else:
        with open(CFG_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
        backup = CFG_PATH + ".bak-hiveuninstall-" + time.strftime("%Y%m%d%H%M%S")
        shutil.copy2(CFG_PATH, backup)
        removed = []
        hooks = cfg.get("hooks", {})
        for event in list(hooks):
            kept = []
            for entry in hooks[event]:
                entry["hooks"] = [h for h in entry.get("hooks", []) if marker not in h.get("command", "")]
                if entry["hooks"]:
                    kept.append(entry)
                else:
                    removed.append(event)
            if kept:
                hooks[event] = kept
            else:
                del hooks[event]
        with open(CFG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        print("hooks removed (backup at %s)" % backup)
    if "--purge" in sys.argv:
        for name in ("hive-state.db", "hive-hook-audit.log", "hive-config.json"):
            p = os.path.join(HERE, name)
            if os.path.exists(p):
                os.remove(p)
                print("deleted", name)
    print("Hive is off. Existing sessions are unaffected either way; new sessions start clean.")

if __name__ == "__main__":
    main()
