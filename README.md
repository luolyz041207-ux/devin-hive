# Hive — one mind across all your AI sessions

**Works with Devin (CLI + Desktop) and Claude Code.** One authoritative memory, every window.

**You have twenty Devin windows open. Why do you have twenty strangers?**

Every AI session starts as a blank slate. You correct it in window A; window B makes the same mistake an hour later. You agree on pytest in the morning; after a context compaction in the afternoon, it's writing unittest again. Your "memory" is you, copy-pasting the same context into every new session like a trained animal.

Hive fixes this with a simple idea: **the state of your collaboration shouldn't live in any window. It should live in one authoritative place every window answers to.**

```
              Hive core (SQLite — one authoritative store on your disk)
                            │
   SessionStart / UserPromptSubmit / PreToolUse / PostCompaction
        ┌───────┬─────────┼─────────┬────────┐
     session  session  session   session   ...every new window
       1        2        3         4
```

![Hive demo — confirm once in window A, every window knows; pause freezes all hands mid-air](assets/demo.gif)

## What it does

- **Confirm once, everywhere.** Confirm a fact or decision in one session. Every other open session — and every session you'll ever open — knows it on its very next turn. No re-opening, no re-pasting, no "please read this file first."
- **Corrections actually stick.** When you correct something, the old value is versioned out of current recall — it can't resurrect itself from a stale summary. The new version wins everywhere, deterministically.
- **Survives context compaction.** The moment a session compacts, Hive re-injects the authoritative state. Compaction amnesia is structurally dead.
- **One pause button for all hands.** Say `hive pause` in any window, and every session's write/exec tools are hard-blocked before they fire — a pre-tool-execution interception, not a polite prompt request. `hive resume` when ready.
- **Your AI can't gaslight you.** The model can *propose* memories, but only you can confirm them. "The user approved this" must trace to an actual confirmation event. Conflicting writes don't silently overwrite — they halt and surface.
- **Honest degradation.** If the state store is unreachable, sessions say so — and write actions are blocked rather than silently approved from cache.

## A day with Hive

```
2:00 PM, window A — you're refactoring the payments module
  you:  hive confirm: decision|testing|This project uses pytest, never unittest

3:30 PM, window B — a brand-new session that has never met you
  before it answers, Hive injects:
    [HIVE DECISION v1] This project uses pytest, never unittest (source user)
  → it writes pytest from the first line. ✅

4:00 PM, window A compacts its context
  → authoritative state is re-injected the moment compaction ends.
    pytest is still pytest. ✅

4:30 PM, you change your mind — in window C:
  you:  hive correct: testing|Actually we've migrated to vitest, vitest wins
  → pytest retires to the version archive; every session's next turn uses vitest. ✅

5:00 PM, something looks risky in window B
  you:  hive pause
  → write/exec tools in windows A, B, C are hard-blocked at the execution gate.
    zero actions fire. You review, then: hive resume ✅
```

## Why not memory files / RAG / rules?

| | rules files | memory/RAG tools | **Hive** |
|---|---|---|---|
| static identity | ✅ | ✅ | ✅ |
| updates without re-pasting | ❌ | partial | ✅ |
| distinguishes *confirmed* from *speculated* | ❌ | ❌ | ✅ |
| old decisions can't resurrect | ❌ | ❌ | ✅ versioned |
| survives compaction | ❌ | partial | ✅ re-injected |
| blocks tool execution on pause | ❌ | ❌ | ✅ pre-tool hook |
| audit trail of every write | ❌ | ❌ | ✅ |

Memory tools record *what the model noticed*. Hive records *what you confirmed*. That difference is everything.

## Install

Requirements: Windows/macOS/Linux, Python 3.8+ stdlib only, Devin (CLI or Desktop) and/or Claude Code. No pip, no npm, no network, no telemetry.

```bash
git clone https://github.com/luolyz041207-ux/devin-hive.git
cd devin-hive
python3 install.py            # for Devin (use python on Windows if needed)
python3 install.py --claude   # for Claude Code  (yes, you can install both)
```

`install.py` backs up your Devin `config.json`, then merges four lifecycle hooks (`UserPromptSubmit`, `SessionStart`, `PreToolUse`, `PostCompaction`) without touching any hooks you already have. Hooks take effect in **new** sessions. Uninstall anytime:

```bash
python uninstall.py           # remove hooks
python uninstall.py --purge   # also delete the state db and logs
```

Optional: copy `hive-config.example.json` to `hive-config.json` to set an identity anchor (e.g. a persona name), a scope name, and your display name.

## Development

Run the stdlib-only regression tests:

```bash
python3 -m unittest discover -s tests -v
```

## Usage

```
hive confirm: fact|owner-name|The owner is Zhenzhen, use Chinese
hive confirm: decision|testing|This project uses pytest, never unittest
hive correct: testing|We migrated to vitest — vitest wins
hive pause      → all sessions' write/exec tools freeze
hive resume     → and thaw
```

Chinese aliases work too: `蜂巢确认:` `蜂巢纠正:` `蜂巢暂停` `蜂巢恢复`.

Records carry category, scope, source, version and status. Corrections advance the version; retractions leave the current recall; concurrent conflicting writes halt instead of last-write-wins.

## How it works

A lifecycle hook script registered in your Devin user config — official hooks API only. No patching, no reverse-engineering, no monkey-patching. One SQLite file, one Python stdlib script. Your cognition never leaves your disk.

- `UserPromptSubmit` → deterministic injection of confirmed decisions/commitments/facts before every generation (history would be retrieved on demand — v2)
- `PreToolUse` → write/exec tools hard-blocked while paused; the pause check and the release decision happen inside one serialized transaction boundary (no check-then-act race)
- `PostCompaction` → authoritative state re-injected after compaction
- audit log: events only — **raw prompt text is never written**

## Honest limitations

- Verified on Devin CLI + Desktop with real two-window acceptance tests (race orders pinned with synchronization barriers — not sleeps). Claude Code supported via its native hooks protocol (`permissionDecision`, `PostCompact`, PascalCase tool names); both clients can share one hive — install both and your Devin and Claude sessions literally read the same mind.
- Plugin/hook execution is officially *best-effort, fail-open*: if the hook process dies, sessions continue without injection. The pause gate is a strong guardrail, **not a security boundary**.
- Single-user, single-machine. This is a personal cognition layer, not a team sync tool.
- Alpha. Battle-tested in one real deployment, but young. Issues welcome.

## Why you want this

Because you're not managing AI sessions — you're collaborating with *one* colleague who happens to sit in many windows. It's time your tools admitted that.

MIT licensed. Named after the beehive: one hive, countless bees — a worker's discovery becomes the swarm's knowledge.
