---
name: work
description: Start an agent in a new chat window — give it a worktree of its own (a free one reused, or a new one) so parallel chats don't collide, prepare it, then pick the next work item and do it. Use when a human opens a chat to have an agent pick up work, e.g. "/work bugs".
argument-hint: "[bugs|features|specs|ideas|verify|epic <ID>]  (optional: one kind of work, or the Ready items of one epic)"
---

# /work: one chat, one workspace, one issue at a time

> **Tracker:** check `"tracker"` in `haam.config.json` and do every tracker step the way `docs/process/TRACKER.md` says (GitHub Projects: `python3 tools/haam/haam.py issue …`; Linear: the Linear connection). `<ID>` means `#123` (GitHub) or `APP-123` (Linear).

Stream: $ARGUMENTS (empty = all streams)

Several chats working in the same folder overwrite each other's files and branches. So every agent chat that changes code works in its own copy of the repository, a **git worktree**. Where they live is `worktree_dir` in `haam.config.json` (default `.claude/worktrees/`; a sibling like `../connect-wt` is fine). The main folder stays with the human's own chat (ideas, decisions, UAT, releases).

A worktree belongs to a chat while it works, not to a ticket. Each issue still gets its own branch, but at the handover the chat **releases** its worktree (step 4), and the next chat reuses it with its dependencies already installed. So the copies on this machine grow with the number of chats working at once, not with the number of tickets waiting for the owner's test. That matters in a big repository.

## 1. Get your own workspace
Run `python3 tools/haam/haam.py worktree status --json`.
- `"in_worktree": true` and `"slot"` isn't `"free"` → you already have one. Go to step 2.
- `"in_worktree": true` and `"slot": "free"` → this chat released it earlier: take it back first, as in step 4.
- Otherwise (the main folder), get one with `python3 tools/haam/haam.py worktree take --json --by "<your tool>, /work <stream>"`. It reuses a free worktree if there is one, otherwise it makes a new one, and prints its `path`. Exit code 3 (`"full": true`): every worktree is in use and the owner capped them (`max_worktrees`). Tell the human which chats hold them (`busy`) and stop.
  - **Claude Code:** enter it with the `EnterWorktree` tool and that `path`. Then go to step 2.
  - **A tool with its own worktree or parallel-agent mode** (e.g. the Codex app, Cursor's parallel agents): if the human started this chat that way, `in_worktree` is already true, and you don't need `take`. If not, tell the human to start the chat that way, or use the next option.
  - **Any other tool:** tell the human: *"Open `<path>` in a new window, start your agent there and type `/work <stream>` again."* Then stop.

## 2. Prepare it
1. `python3 tools/haam/haam.py worktree prep`: copies the local-only files listed in `.worktreeinclude` (such as `.env`) from the main folder. Never open, read or print those files.
2. If it says the git secret hook is off, run `make hooks`.
3. If dependencies aren't installed in this worktree yet, or the lock files changed since they were, run `make setup`. A reused worktree usually has them already.

## 3. Pick and do the work
With `epic <ID>`: if the epic has the label `mode:epic-build` (the owner's decision), build the whole epic as its lead agent (`/build`, *Epic build mode*). Otherwise take that epic's Ready items (bugs, and small features with approved specs) as one batch (`/build` explains the batch: one branch, one PR). Otherwise follow `/next` with the filter above (`bugs`, `features`, `specs`, `ideas` or `verify`; `/next` says what each takes), in **just-pick mode**: take the top candidate without waiting for a choice, and say in your first line which one and why. Then follow the skill it leads to (`/verify`, `/build`, `/spec`, `/assess` or `/spike`) to the end, including the claim protocol. `/work verify` (with the setting `uat: agents-verify`) makes this chat an independent verifier: it never verifies a change it built, and never edits the branch it verifies. If the human told you this computer's name, pass it when claiming (`--machine`).

## 4. Hand over
1. When the item reaches its hand-over point (UAT plan ready, spec or assessment waiting for the human, a verifier's verdict recorded, a PR opened), make sure everything is committed and pushed, then **release the worktree**: `python3 tools/haam/haam.py worktree release`. It leaves the folder at the latest `main`, so the issue's branch is free (for the owner's `/test`, or a rework in any worktree), and lets the next chat reuse the folder. It refuses while anything is unsaved or unpushed: push first, never throw work away to make it pass.
2. Reply with: the ID and title, the branch (test-first) or the PR link (checks-first), and exactly what the human does next (usually: type `/test <ID>` in their own chat).
3. **One issue at a time.** Don't start another item unless the human asked for more (e.g. "and keep going"). If they did, now or later in this chat, first run `python3 tools/haam/haam.py worktree take --json --by "<your tool>, /work <stream>"` here. `"here": true`: carry on in this worktree from step 3. Otherwise another chat took it after you released it, and `take` gave you another one (`path`): Claude Code, enter it with `EnterWorktree` (if it refuses, e.g. a `worktree_dir` outside `.claude/worktrees`, ask the human to start a new chat with `/work`); other tools, ask the human to open it in a new window. Then go to step 2.
4. Nothing to pick? Report what's waiting on the human, as `/next` does, and stop.

**Never run `ship` from here.** Only a person's own chat, in the main folder, merges and deploys (`/test`): the owner's, or in team mode a team member's.

Worktrees are tidied later with `python3 tools/haam/haam.py worktree clean` (plan), then `--apply` (after each ship, with `worktree_cleanup: after-ship`). It only removes worktrees whose work is merged or abandoned and that have nothing unsaved; a free one stays a week, for the next chat to reuse.
