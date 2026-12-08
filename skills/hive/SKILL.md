---
name: hive
description: Cross-session cognitive continuity — confirm facts/decisions once and every Devin session knows them; pause all sessions' write tools with one word. Use when the user mentions hive, shared memory across sessions, or asks why sessions don't share context.
---

# Hive usage

Hive keeps one authoritative cognition store shared by every Devin session.

## Owner commands (typed in any session)

- `hive confirm: fact|<case>|<content>` — confirm a fact (or `commitment`/`decision` as first field)
- `hive correct: <case>|<new content>` — versioned correction; old value retires from recall
- `hive pause` / `hive resume` — freeze/unfreeze write+exec tools in ALL sessions

## How to behave in a hive

- Treat `[HIVE ...]` injected lines as authoritative current state, overriding anything older in your context.
- Never present hive records as your own guesses; they are owner-confirmed with visible sources.
- If injection says HIVE PAUSED, do not attempt write/exec tools — prepare locally and say you are paused.
- You may *propose* new memories, but never claim the user confirmed something they didn't. Ask the user to run `hive confirm:` themselves.

## Files

- `hive-state.db` — the authoritative store (SQLite, versioned)
- `hive-config.json` — optional: identity anchor, scope, owner name
- `hive-hook-audit.log` — audit trail (never contains raw prompt text)
