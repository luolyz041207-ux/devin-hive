# -*- coding: utf-8 -*-
import contextlib
import io
import json
import os
import shlex
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import hive_hook
import install
import uninstall
from state_service import ConflictError, StateService


def quiet_call(fn, *args, **kwargs):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn(*args, **kwargs)
    return buf.getvalue()


class InstallerTests(unittest.TestCase):
    def run_install(self, cfg_path):
        with mock.patch.object(install, "DEVIN_CFG", cfg_path), \
                mock.patch.object(sys, "argv", ["install.py"]):
            quiet_call(install.main)

    def run_uninstall(self, cfg_path):
        with mock.patch.object(uninstall, "DEVIN_CFG", cfg_path), \
                mock.patch.object(sys, "argv", ["uninstall.py"]):
            quiet_call(uninstall.main)

    def hive_entries(self, cfg, event):
        return [
            hook
            for entry in cfg.get("hooks", {}).get(event, [])
            for hook in entry.get("hooks", [])
            if install.command_runs_hive_hook(hook.get("command", ""))
        ]

    def test_devin_config_path_is_xdg_style_on_posix(self):
        if os.name == "nt":
            self.skipTest("Windows uses APPDATA")
        expected = os.path.join(os.path.expanduser("~"), ".config", "devin", "config.json")
        self.assertEqual(install.DEVIN_CFG, expected)
        self.assertEqual(uninstall.DEVIN_CFG, expected)

    def test_install_creates_parent_registers_once_and_uses_current_python(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = os.path.join(td, "new-parent", "devin", "config.json")
            self.run_install(cfg_path)
            self.run_install(cfg_path)

            with open(cfg_path, encoding="utf-8") as f:
                cfg = json.load(f)
            for event in install.EVENTS_DEVIN:
                hits = self.hive_entries(cfg, event)
                self.assertEqual(len(hits), 1, event)
                if os.name != "nt":
                    parts = shlex.split(hits[0]["command"])
                    self.assertEqual(parts[0], sys.executable)
                    self.assertTrue(parts[1].endswith("hive_hook.py"))

    def test_install_migrates_legacy_unquoted_spaced_hook_path(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = os.path.join(td, "devin", "config.json")
            os.makedirs(os.path.dirname(cfg_path))
            spaced_dir = os.path.join(td, "hive copy")
            os.makedirs(spaced_dir)
            spaced_hook = os.path.join(spaced_dir, "hive_hook.py")
            with open(spaced_hook, "w", encoding="utf-8") as f:
                f.write("# placeholder")
            legacy = "python " + spaced_hook
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({
                    "hooks": {
                        "UserPromptSubmit": [
                            {"hooks": [{"type": "command", "command": legacy, "timeout": 1}]}
                        ]
                    }
                }, f)

            self.run_install(cfg_path)

            with open(cfg_path, encoding="utf-8") as f:
                cfg = json.load(f)
            hits = self.hive_entries(cfg, "UserPromptSubmit")
            self.assertEqual(len(hits), 1)
            self.assertNotEqual(hits[0]["command"], legacy)
            self.assertEqual(hits[0]["timeout"], 8)

    def test_install_migrates_moved_checkout_with_spaced_hook_path(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = os.path.join(td, "devin", "config.json")
            os.makedirs(os.path.dirname(cfg_path))
            missing_hook = os.path.join(td, "moved copy", "devin-hive", "hive_hook.py")
            legacy = "python " + missing_hook
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({
                    "hooks": {
                        "UserPromptSubmit": [
                            {"hooks": [{"type": "command", "command": legacy, "timeout": 1}]}
                        ]
                    }
                }, f)

            self.run_install(cfg_path)

            with open(cfg_path, encoding="utf-8") as f:
                cfg = json.load(f)
            hits = self.hive_entries(cfg, "UserPromptSubmit")
            self.assertEqual(len(hits), 1)
            self.assertNotEqual(hits[0]["command"], legacy)

    def test_install_does_not_rewrite_hook_that_only_mentions_hive_hook(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = os.path.join(td, "devin", "config.json")
            os.makedirs(os.path.dirname(cfg_path))
            unrelated = "python /tools/other.py hive_hook.py"
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({
                    "hooks": {
                        "UserPromptSubmit": [
                            {"hooks": [{"type": "command", "command": unrelated}]}
                        ]
                    }
                }, f)

            self.run_install(cfg_path)

            with open(cfg_path, encoding="utf-8") as f:
                cfg = json.load(f)
            hooks = [
                hook
                for entry in cfg["hooks"]["UserPromptSubmit"]
                for hook in entry.get("hooks", [])
            ]
            self.assertIn({"type": "command", "command": unrelated}, hooks)
            self.assertEqual(len(self.hive_entries(cfg, "UserPromptSubmit")), 1)

    def test_install_refreshes_stale_hive_command_without_duplicating(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = os.path.join(td, "devin", "config.json")
            os.makedirs(os.path.dirname(cfg_path))
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({
                    "hooks": {
                        "UserPromptSubmit": [
                            {"hooks": [{"type": "command", "command": "python /old/path/hive_hook.py", "timeout": 1}]}
                        ]
                    }
                }, f)

            self.run_install(cfg_path)

            with open(cfg_path, encoding="utf-8") as f:
                cfg = json.load(f)
            hits = self.hive_entries(cfg, "UserPromptSubmit")
            self.assertEqual(len(hits), 1)
            self.assertNotEqual(hits[0]["command"], "python /old/path/hive_hook.py")
            self.assertEqual(hits[0]["timeout"], 8)

    def test_install_and_uninstall_preserve_existing_config(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = os.path.join(td, "devin", "config.json")
            os.makedirs(os.path.dirname(cfg_path))
            original = {
                "permissions": {"allow": ["Read(**)"]},
                "hooks": {
                    "UserPromptSubmit": [
                        {"hooks": [{"type": "command", "command": "echo keep"}]}
                    ]
                },
            }
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(original, f)

            self.run_install(cfg_path)
            self.run_uninstall(cfg_path)

            with open(cfg_path, encoding="utf-8") as f:
                cfg = json.load(f)
            self.assertEqual(cfg["permissions"], original["permissions"])
            user_prompt_hooks = cfg["hooks"]["UserPromptSubmit"][0]["hooks"]
            self.assertEqual(user_prompt_hooks, [{"type": "command", "command": "echo keep"}])
            for event_entries in cfg.get("hooks", {}).values():
                for entry in event_entries:
                    for hook in entry.get("hooks", []):
                        self.assertNotIn("hive_hook.py", hook.get("command", ""))


class StateServiceTests(unittest.TestCase):
    def test_versioned_update_conflict_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            db = os.path.join(td, "state.db")
            svc = StateService(db, scopes=["test"])
            rec = svc.confirm_new("testing", "decision", "test", "user:test", {"text": "pytest"})
            row = svc.recall("test")[0]
            svc.update(row["id"], row["version"], payload={"text": "vitest"}, source="user:test")
            with self.assertRaises(ConflictError):
                svc.update(row["id"], 1, payload={"text": "stale"}, source="user:test")
            rows = svc.recall("test")
            self.assertEqual(json.loads(rows[0]["payload"])["text"], "vitest")
            self.assertEqual(rows[0]["version"], 2)
            self.assertEqual(rec["case_id"], "testing")
            svc.close()

    def test_pause_resume_round_trip(self):
        with tempfile.TemporaryDirectory() as td:
            svc = StateService(os.path.join(td, "state.db"), scopes=["test"])
            self.assertFalse(svc.pause_state("test")["active"])
            svc.pause("test", "user:test")
            self.assertTrue(svc.pause_state("test")["active"])
            svc.resume("test", "user:test")
            state = svc.pause_state("test")
            self.assertFalse(state["active"])
            self.assertEqual(state["version"], 2)
            svc.close()


class HookTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.db = os.path.join(self.td.name, "hive-state.db")
        self.config = os.path.join(self.td.name, "hive-config.json")
        self.audit = os.path.join(self.td.name, "audit.log")
        with open(self.config, "w", encoding="utf-8") as f:
            json.dump({
                "identity": "test identity",
                "scope": "test",
                "scopes": ["test"],
                "owner": "臻臻",
            }, f, ensure_ascii=False)
        patcher = mock.patch.multiple(hive_hook, DB=self.db, CONFIG=self.config, AUDIT=self.audit)
        patcher.start()
        self.addCleanup(patcher.stop)

    def call_user_prompt(self, prompt):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            hive_hook.handle_user_prompt({"prompt": prompt, "session_id": "test-session"})
        return out.getvalue().strip()

    def call_pretool(self, tool):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            hive_hook.handle_pretool({"tool_name": tool, "session_id": "test-session"}, "devin")
        return out.getvalue().strip()

    def test_confirmed_record_is_injected(self):
        svc = StateService(self.db, scopes=["test"])
        svc.confirm_new("testing", "decision", "test", "user:test", {"text": "use pytest"})
        svc.close()

        raw = self.call_user_prompt("hello")
        obj = json.loads(raw)
        ctx = obj["hookSpecificOutput"]["additionalContext"]
        self.assertIn("test identity", ctx)
        self.assertIn("use pytest", ctx)
        self.assertIn("[HIVE DECISION v1]", ctx)

    def test_hive_confirm_command_writes_user_confirmed_record(self):
        raw = self.call_user_prompt("hive confirm: decision|testing|pytest wins")
        obj = json.loads(raw)
        self.assertIn("[HIVE CONFIRMED]", obj["hookSpecificOutput"]["additionalContext"])

        svc = StateService(self.db, scopes=["test"])
        rows = svc.recall("test")
        svc.close()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["case_id"], "testing")
        self.assertEqual(rows[0]["source"], "user:臻臻")
        self.assertEqual(json.loads(rows[0]["payload"])["text"], "pytest wins")

    def test_pause_blocks_devin_claude_and_local_write_exec_tools(self):
        svc = StateService(self.db, scopes=["test"])
        svc.pause("test", "user:test")
        svc.close()

        for tool in ("exec", "write", "edit", "notebook_edit", "local_exec", "local_write", "local_multi_edit", "Bash", "MultiEdit"):
            raw = self.call_pretool(tool)
            self.assertTrue(raw, tool)
            obj = json.loads(raw)
            self.assertEqual(obj["decision"], "block", tool)
            self.assertIn("HIVE PAUSED", obj["reason"], tool)

        self.assertEqual(self.call_pretool("read"), "")

    def test_unreachable_state_blocks_protected_tool(self):
        os.remove(self.db) if os.path.exists(self.db) else None
        hive_hook.DB = os.path.join(self.td.name, "missing-dir", "state.db")
        raw = self.call_pretool("exec")
        obj = json.loads(raw)
        self.assertEqual(obj["decision"], "block")
        self.assertIn("Hive state unreachable", obj["reason"])


if __name__ == "__main__":
    unittest.main()
