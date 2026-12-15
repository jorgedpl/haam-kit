# Changelog

All notable changes to the HAAM kit. The format follows [Keep a Changelog](https://keepachangelog.com) and the project uses [semantic versioning](https://semver.org).

Each release lists **Migration** steps when a project needs to do more than run `haam.py update`.

## [Unreleased]

## [1.24.0] - 2026-12-10

The agents' lane (`uat: agents-verify`, since 1.20.0) goes by case, as the field project it comes from asked (issue #24): "Test whatever can be tested in simulators: if it is the full ticket, be it; if it is part of the ticket, be it too."

### Changed
- **The agents' lane goes by case, not by ticket.** Each test case of a UAT plan says where it can be shown, in a new `Where` column: `test` (a test run, a local run or a test environment), `simulator` (a simulator or emulator), `device` (only a real phone or other device) or `person` (a person's judgement: new design or wording, feel or speed). The verifier runs every `test` and `simulator` case. If that is every case, the ticket is verified and needs no test of the owner's, as before. If some cases need a real device or a person, the ticket is **partly verified**: only those cases go to the owner, and the verified ones aren't asked again. A cell that says anything else, or nothing, counts as the owner's, and so does a plan without the column. The plan's line `Needs a person:` is gone: the cases say it.
- **"Anything on a device is the owner's" is no longer a rule of the lane.** A phone app's change takes the lane like any other, case by case: what a simulator shows, an agent runs; what needs the real device stays the owner's.
- **`owner_test_paths` now keeps the owner's own approval, not the whole test.** A change under one of those areas still goes to a verifier first, which runs every case an agent can show and records it; the ticket is then partly verified and waits in `UAT` for the owner's own pass, with the verifier's record as evidence.
- **A partly verified ticket has its own marks:** the label `partly-verified`, a `🔎 Partly verified by agents` comment that lists *Verified by an agent* and *For the owner* (and carries the case numbers for tools in a hidden `haam-verify` line), status `UAT`, and the commit status `agent-verified` as `pending`, never `success`. It is never the owner's pass and never ships by itself.
- **`haam.py lane <ID>`** now answers `agents`, `agents, then owner` (`both` in `--json`) or `owner`, with the cases on each side. `owner` as a whole: the label `owner-test`, rework after the owner's failed test, commits kept from a prototype, no plan, a plan without the `Where` column, or no case an agent can show.
- **`haam.py verify-result --verdict verified`** records a full or a partial verification by what is left for the owner. New: `--owner-cases <numbers> --reason "<why>"` hands the owner a case the plan gave to an agent (a verifier never takes one of the owner's), and `--simulator "<which>"` is required when the plan has `simulator` cases: it names where they ran.
- **`ship`** takes a partly verified ticket only on the owner's own pass. Until then `ship --plan` names it under *Left out* with what is still theirs ("partly verified by agents (claim …); still yours to test: case 3"), also when nothing else has passed. Once passed, it goes in with the owner's passes, the plan says which cases an agent verified, and the release PR's table says "Tested and passed by @owner on <date> (their part: case 3); cases 1, 2 verified by agents (claim <id>) on <date>".
- **A failed part goes back through the verifier.** When the owner fails their part of a partly verified ticket, the rework goes to a verifier again (the fix changes what the agent's cases ran on), and then only the owner's part comes back to them. A ticket whose whole test the owner failed stays theirs, as before. `handover` takes `uat-failed` off such a rework when it goes to a verifier.
- **Partly verified tickets count toward the shadow start and the spot-checks**, as verified ones do. During the shadow start, the owner tests a partly verified ticket's verified cases too, so the two can be compared; every 10th verification, full or partial, is verified again on another model.
- **Team mode (1.23.0) and the agents' lane:** what a verifier leaves for a person (a partly verified ticket's other cases, or a `needs-owner` verdict) goes to the team member whose chat built the ticket: the hand-over and the verdict mention them, not the owner. Unless the issue has `owner-test`, which stays the owner's own test. In team mode a `needs-owner` verdict no longer adds `owner-test` (that made the owner the only one who could pass it); the lane reads the verdict instead, so a later hand-over stays a person's test.
- `/verify`, `/uat`, `/test`, `/next`, `/haam-settings`, AGENTS.md (§7, also its team mode), GATES.md (G4) and the UAT plan template say the same, in every language the kit has. `metrics` counts partly verified tickets.

### Fixed
- **Rework after the owner's failed test stays the owner's, also once its label is gone.** `issue status <n> UAT` takes `uat-failed` off a rework handed over again, and the lane read only the label: such a ticket could then be handed to a verifier. The lane now reads the `❌ UAT failed` comment as well.
- **One owner's ticket makes its whole branch the owner's.** A branch shared by several tickets ships as one, but the lane looked at one ticket: with one of them pulled back (`owner-test`) or failed by the owner, a verification of another could still ship the branch. The lane now reads the other open tickets the branch's commits name (`#12: …`) and the one it is named after.

### Migration
- `haam.py update`, then `python3 tools/haam/haam.py github --apply` for the new label `partly-verified`.
- UAT plans need the `Where` column for the lane to give any case to an agent; a plan without it is the owner's test, as it was before the lane. That includes tickets handed over or verified before the update with a plan that says `Needs a person: no`: `ship --plan` lists them as yours to test. To give them back to a verifier, add the column to their plans and hand them over again (`/uat`).
- If you listed an app under `owner_test_paths` only because it runs on a device, you can take it off the list (`settings --set owner_test_paths=<area>= --human`): its `device` cases stay yours case by case.

## [1.23.0] - 2026-12-09

### Added
- **Team mode: the team holds the gates, and the owner is no longer the step every change waits for.** New setting `mode` (Team) and the list `team_github`. With `owner`, the default, nothing changes. With `team`, the people in `team_github` hold the gates beside the owner and the backup approvers:
  - the release gate counts their `uat-passed`, `uat:skip` and `gate-override` with its `OVERRIDE:` comment, and the AI reviews count their `ai-review-overruled`, as they count the owner's. Never a bot, and nobody without `product_owner_github`;
  - so the developer who built a change tests it (`/test`), passes it and ships it from their own chat, and they triage, decide and approve specs too. AGENTS.md tells agents to read "the owner" in the skills as the person running the chat, except for the settings and `owner-test`;
  - production deploys can be approved by the team as well (`settings --apply` or `github --apply`; a GitHub environment takes at most 6 approvers, and the tool says who is left out);
  - the owner keeps visibility and their levers: ideas, epics, specs and priorities. To test one change themselves, they label its issue `owner-test`: then only their (or a backup approver's) pass and override count, the no-UAT lane is off, and adding or removing the label re-checks the open PRs.
- `/haam-setup` asks whether one owner or a team holds the gates; `/haam-settings`, AGENTS.md §2, §3 and §7, `/work`, `/build` and `/test` describe team mode. README, GATES.md, LIFECYCLE.md (a team member role) and DECISIONS.md describe it in every language.

**Migration:** none. To turn it on: `python3 tools/haam/haam.py settings --set team_github=alice,bob --set mode=team --apply --human` (`--apply` lets the team approve deploys), then merge `haam.config.json` to `main`: the gate and the reviews read it there. Consider `deploy_approval: automatic` and a higher `max_in_uat` for a whole team's tests.

## [1.22.0] - 2026-12-08

### Added
- **The docs lane: docs-only PRs of epic briefs, specs and assessments can merge by themselves.** New setting `docs_merge` (Shipping). With `owner`, the default, nothing changes: CI, the AI reviews and the release gate pass a docs-only PR without running, and the owner merges it. With `auto`, the gate turns on GitHub's auto-merge for a docs-only PR whose files are all under `docs/epics/`, `docs/specs/` or `docs/assessments/`, so a brief from `/epic` or a split spec from `/spec` reaches `main` without a click. Agents still never merge.
  - Content the owner approves in chat anyway. Anything agents read as rules still waits for the owner: `docs/process/`, `docs/product/`, ADRs in `docs/decisions/`, `docs/templates/`, `AGENTS.md`, the skills, any `.md` outside `docs/`, and every protected path. A file moved in from outside counts by its old path too.
  - The gate's description says which lane applies, or why the owner merges it (for example `docs/decisions/0002-use-x.md isn't a brief, spec or assessment`).
  - An approved spec changed this way is still caught when it's built: the build PR's reviewer compares `docs/specs/` with the approved commit.
  - GitHub Projects only, with the `HAAM_PROJECT_TOKEN` secret, as for the no-UAT lane. Unlike that lane, it doesn't depend on the `ci` and `review` settings, because docs-only PRs skip both.
- `/epic` and `/spec` open their docs PRs ready, not draft, and say who merges them. AGENTS.md §7, `/haam-settings`, GATES.md, LIFECYCLE.md, DECISIONS.md and GITHUB-SETUP.md describe the lane, in every language.

**Migration:** none. To turn it on: `python3 tools/haam/haam.py settings --set docs_merge=auto --human`, merge `haam.config.json` to `main` (the gate reads it there), and make sure auto-merge is allowed (`haam.py github --apply`).

## [1.21.0] - 2026-12-08

### Changed
- **A worktree belongs to a chat while it works, not to a ticket, so a big repository isn't copied once per ticket.** Before, a worktree stayed on its ticket's branch until that ticket shipped, and each new chat made a new copy, so the copies (with their installed dependencies, 1–2 GB each) grew with every ticket waiting for the owner's test. Now each issue still gets its own branch, but:
  - at the handover (UAT plan, spec, assessment, spike, verdict or PR) the chat runs `haam.py worktree release`. It refuses while anything is unsaved or unpushed, then leaves the folder at the latest `main` and marks it free, so the branch is free too (for `/test`, or a rework in any worktree);
  - `haam.py worktree take` gives a chat a worktree: a free one first (its dependencies already installed), otherwise a new one. Run in a chat's own released worktree it keeps it, unless another chat took it meanwhile. Two chats starting together never get the same one. `/work`, `/next`, `/test`'s rework worker and epic slice workers use it;
  - a worktree nobody marked (made by hand or by an agent tool) is reused once it has gone a day unused with nothing unsaved, nothing unpushed and no program in it;
  - `worktree release <folder>` frees another worktree that still holds a branch a chat must rework, when no program runs in it and nothing would be lost;
  - `worktree clean` keeps a free worktree for a week, for the next chat to reuse;
  - `worktree status` and `list` show which worktrees are free.
- **New setting `max_worktrees`** (Housekeeping, default 0: no cap): the most agent worktrees on a computer. At the cap, `take` exits 3 and names the chats holding them, and the new chat waits. In a big repository, set it to the most chats you run at once.

**Migration:** none. Existing worktrees keep working. One that never ran `release` is reused once it has gone a day unused, or freed with `worktree release <folder>`.

## [1.20.0] - 2026-11-19

Fixes and features from a busy test-first project with two Macs and many agent chats: its machine-lock and gate changes, brought up from its copy with their tests, and what its owner asked for next.

### Security
- **Only the owner's word passes the release gate.** `uat-passed`, `gate-override` with its `OVERRIDE:` comment, `ai-review-overruled` and the issue's `uat:skip` count only when `product_owner_github` or one of `backup_approvers_github` (in `haam.config.json` on main) added or wrote them, never a bot or a workflow token. With no owner configured, none counts. The gate's description says whose label didn't count. Known limit: while agents sign in to GitHub as the owner, GitHub can't tell them apart; this stops bots, workflow tokens and every other account.
- **The gate runs from main's copy.** `gates.yml` triggers on `pull_request_target`, so a PR that edits it is still judged by main's gate. It checks out and runs nothing from the PR (a test fails if a checkout, a local action or the PR's head as a ref appears).
- **Both AI reviewers read the steering files from the base branch:** every `AGENTS.md` and `CLAUDE.md`, the files the root `CLAUDE.md` imports, `.agents/`, `.claude/`, `.mcp.json`, `docs/process/GATES.md`. A PR's changes to them are in its diff, never in the instructions of the review that judges it.

### Fixed
- **`exclusive` hands a run to the other machine only when that machine can run it.** Before handing a waiting `make` run to `HAAM_REMOTE_RUNNER`, it now runs `make --version` there, in the same login shell the run uses. A runner that fails it isn't counted as free: the run waits here instead, with one warning that names the runner and its first error line. Before, a runner that couldn't run `make` (for example a new Xcode whose licence nobody had accepted, where every `make` exits 69) failed every run it was handed at once. By design such a run is never repeated here, so each one looked like a failed check of the change.
- **A run whose connection to the other machine drops is never run again here.** ssh's exit 255 used to read as "it didn't start there", so a connection that timed out 40 minutes into `make check` started the whole run again on this machine. `exclusive` now reads the output as it comes back: once the other machine says the command is running, its exit code is the answer, a dropped connection included. A connection that never opened still waits here.
- **A dead run or a dead ticket on the other machine no longer blocks it.** A lock whose holder is gone, or a queue ticket left by a dropped connection, counted as busy, so no waiting run went there until someone cleared it by hand. The other machine's lock is now read with its holder, its age and its live waiters, and dead entries count as nothing.
- **A run on the other machine checks against this machine's `main`.** It diffed against the other clone's own, older `origin/main`, so a changed-files check there ran everything. The run now carries this machine's commit and its base (`HAAM_BASE_COMMIT`), and `make setup`'s log goes in the temporary worktree's git folder, not its tree.
- **The other machine's `exclusive` waits as long as this run was told to** (`--timeout`, `--quiet`), not its own 60 minutes.
- **Only what a process itself runs counts as a heavy run.** A shell whose command text names a heavy run (a loop that reads a log, a waiter's own wrapper) runs nothing heavy itself, and counting it deadlocked the queue.
- **A fallback keeps its place in the queue.** A run that went to the other machine and couldn't start there waits here from where it was, not at the back.
- **`.worktreeinclude` copies folders too** (a trailing `/`), with their symlinks kept as links, so an SDK's frameworks reach a new worktree intact.
- **The other machine's lock can't be read** (on a Mac whose new Xcode licence nobody accepted, `python3` fails there like `make` does): the run stays here, and the wait says why once.
- **Rework handed over for another test loses its `uat-failed` label.** The label stayed on until the pass, so a ticket back in `UAT` still read as "not fixed yet" to anything that looks at it (a test-branch composer left reworked tickets off its stack). `haam.py issue status <n> UAT` now removes it and prints the round, and `/uat` starts the hand-over comment with `🔁 Rework, round <N>` instead (N counts the `❌ UAT failed` comments). On Linear, `/uat` says to do the same by hand.
- **A settings change no longer waits for the main folder to be free.** While the owner's other chat had a branch checked out there for a test (`checkout-pr`), `settings --set … --human` couldn't write `haam.config.json` without leaving an unsaved change under the running test. When the main folder isn't on `main` (another branch or commit checked out), the change is now made in a temporary worktree of a fresh `origin/main`, committed on `chore/haam-settings-<date-time>`, pushed and opened as a PR that says what changed. The main folder's files stay as they were, and the temporary worktree is removed. On `main` nothing changes. Agents' worktrees are still refused.

### Added
- **A settings window that counts at once, on this computer.** `settings --set max_in_uat=100 --until 2026-11-23 --human` (a last day, or a date and time, local time) writes the value in `haam-settings-window.json` in the git common folder, next to the machine lock, so every chat and worktree on this computer reads it at once and `haam.config.json` keeps the normal value. It ends by itself; `settings --clear-window max_in_uat --human` ends it early. Only the limits take one (`max_open_prs`, `max_in_uat`, `max_review_rounds`, `max_pr_lines`). `settings` and `doctor` list the open windows with their end. `config --max-in-uat N --until … --human` opens the same window, and `config --end-batch-window` ends both limits' windows; a batch window already in `haam.config.json` still counts until its last day.
- **`exclusive --max-run <minutes>`** stops the command and everything it started once it runs that long, and exits 125 (its result is unknown). A run sent to the other machine gets 180 minutes unless given, so one stuck run can no longer hold that machine for days.
- **A lock held far longer than any check takes is said.** Past 3 hours, the waiting line says who holds it and since when, `doctor` warns (for this machine's lock and the other machine's), and the issue the run names (`"chat A, #12"`) gets one comment. A run stopped at its ceiling is commented on once the same way, from whichever machine sees it. Nothing is stopped automatically except at `--max-run`.
- **`ship --plan`** shows what `ship` would do and changes nothing: the release's exact changes in the tool's own order, what's left out and why, any clash and with which change, the files, protected areas and anything that looks like a database migration (`--json` too). It composes the release the same way `ship` does, in a temporary worktree, so a plan can't disagree with the merge.
- **A new release while an earlier one waits for its deploy** (`grouping: release`, `deploy: manual`). A merged release that isn't live yet no longer holds up the next one: the next `ship --all --human` builds a release from what passed since, and one `ship --all --human --live` closes every release the deployed commit contains (`--deployed <sha>` when the deploy took an older commit). Before, new passes waited until the earlier release was live.
- **A release cadence: `/cadence` and `haam.py cadence`.** The owner sets the rhythm: `release_after_passed` (a release once this many changes have passed) and `release_after_days` (or once the oldest has waited that long, so a quiet week still ships); an `Urgent` or `security` issue is due at once. `/cadence` prepares the release with `ship --plan` and asks the owner for `ship`, the deploy and `live`: nothing ships on its own. `release_targets` (`config --release-target ios='apps/ios/**' --human`) counts the changes touching a build that ships on its own (a phone app) since its last build (`cadence --built ios --human`). Both settings are 0 (only on request) by default.
- **`ship --first <ID>` and `--without <ID>`** choose the release's composition: `--first` puts a change in first (a passed change it clashes with is left out, to rebase); `--without` leaves a passed change for the next release.
- **`exclusive --report` says whether the queue is a bottleneck.** Every run through `exclusive` (passed, failed, stopped, gave up waiting, sent to the other machine) adds one line to `haam-exclusive.log.jsonl` beside the lock: who, the command, branch and commit, when it asked, started and ended, its exit code and the machine that ran it. `exclusive --report [--days N] [--json]` adds them up per day: runs, median and longest wait, median and longest run, how many went to the other machine, gave up or were stopped, and how many failed there and then passed here on the same commit (a sign the runner was broken, not the change). `doctor` shows the last 7 days in one line. The log keeps its last 3,000 lines once it passes 1 MB, and a log that can't be written never changes a run's result.
- **Agents verify; the owner is told (`uat: agents-verify`).** A new value of the `uat` setting, for GitHub Projects. A change whose plan says `Needs a person: no`, and that touches none of the owner's own areas, is checked by an independent verifier agent at the handed-over commit instead of waiting in `UAT`. The owner names those areas in the new setting `owner_test_paths` (named areas of path patterns: `settings --set owner_test_paths=sign-in=src/auth/** --human`); the lane is refused while the list is empty. The verifier's marks are its own (the commit status `agent-verified`, the label `verified-by-agents`, a `🔎 Verified by agents` comment), never the owner's pass, and a verified ticket ships only on the owner's `ship`.
- **`haam.py lane <ID>`** says who checks a ticket, `agents` or `owner`, with the first reason that applies: the label `owner-test`, the label `uat-failed`, a file under `owner_test_paths` (a renamed file by both names), commits kept from a prototype, or the plan's `Needs a person:` line. It reads the lane's settings from `main`, so a branch can't change its own lane, and says whether a verification still counts.
- **`haam.py handover <ID>`** is `/uat`'s hand-over with the lane on: lane `agents` goes to `In Review` with the label `verifying` and `🧪 Ready for verification` (branch and head), once the plan has its four new lines under *Agent pre-check* (`Needs a person`, `Verified at`, `Risk`, `Undo`); lane `owner` goes to `UAT` as today, with the reason in the comment's first line.
- **`/verify <ID>`, `issue claim <n> --for verify` and `haam.py verify-result`.** A fresh chat that didn't build the change claims it, works detached at the handed-over commit in its own worktree, runs heavy runs through `exclusive`, has a second fresh session try to disprove each serious finding, and records `verified`, `not-verified` (back to `Ready` with `verify-failed`) or `needs-owner` (`owner-test`, `UAT`). `verify-result` refuses when the lane is the owner's, when the commit isn't the branch's tip on GitHub, in a worktree that has the branch checked out, and for the build's own claim; after `max_review_rounds` sent back, only `needs-owner` is left. `/work verify` and `/next` take verification before other work.
- **A later push ends a verification**, unless it changes only `docs/uat/` or `docs/changes/`; `/next` offers the ticket for verification again.
- **Pulling back:** `test <ID> myself` (`issue label <n> --add owner-test`) takes a ticket out of the agents' lane and into `UAT`; only the owner removes `owner-test` (`--remove` needs `--human`). Agents can't add `verified-by-agents` with `issue label`.
- **A shadow start and spot-checks.** The first `agents_verify_shadow` verified tickets (default 10) still go to the owner's test too, so the two can be compared; every 10th verified ticket gets the label `spot-check` for a second verifier on another model. `metrics` counts hand-overs, verified, sent back, needs-owner, pull-backs (and whether the owner's test then failed), bugs and reverts naming a verified ticket, and the hours from hand-over to verdict.
- **A release tells the two kinds of pass apart.** With the agents' lane on, `ship --plan` lists the tickets verified by agents apart from the ones the owner passed (ID, title, risk), and the owner answers `ship`, `ship without <IDs>` (`--without`) or `later`. A verified ticket goes in only while its verification still covers the branch, its lane is still `agents` against today's `main` and it has no `owner-test`; each one left out is named with its reason. The release PR's table says per change "Tested and passed by @owner on <date>" or "Verified by agents (claim <id>) on <date>". The lane needs `grouping: release` for now (settings refuse it otherwise): one PR per verified change isn't in the kit yet.

### Changed
- **A release takes passed changes by issue number as a number** (`#852` before `#1879`; it used to sort them as text), and says so in its description.
- **Two passed changes that clash stop the release with a question,** instead of the sort order deciding which one is left out: `ship` names both and asks which goes first (`--first`). A change that conflicts with `main` itself is still left out, to rebase.

### Migration
- **Before you merge this update,** check that `product_owner_github` is set (`doctor` says so), and add `backup_approvers_github` for anyone else who passes UAT or overrides the gate (`config --backup-approvers "login1,login2"`). Otherwise no label of theirs counts any more.
- **The gate changes over in two steps.** The PR that brings the new `gates.yml` is judged before main has it, and main's old copy knows no `pull_request_target`, so `update` writes it with a `pull_request` trigger too (the report says "step 1 of 2"): that run, the PR's own copy, posts `release-gate` only while main's copy is the old one, and nothing afterwards. **Once the update is on main, run `/haam-update` again, or `haam.py changeover --apply` on a branch:** it removes that trigger, so a PR can no longer run its own copy of the gate. `doctor` warns until it's done. A security review of the step-1 PR may flag that window; it closes with step 2.
- Optional, to turn on the agents' lane (GitHub Projects): run `python3 tools/haam/haam.py github --apply` for the new labels (`verifying`, `verified-by-agents`, `verify-failed`, `owner-test`, `spot-check`). Then, in `/haam-settings`, name the areas that always stay yours (`settings --set owner_test_paths=<area>=<pattern>,<pattern> --human`, once per area; include the gates: `AGENTS.md`, `.agents/**`, `tools/haam/**`, `.github/**`, `haam.config.json`), then `settings --set uat=agents-verify --human`, and merge `haam.config.json` to `main`: the lane reads its settings from there.
- `haam.py update`.

## [1.19.0] - 2026-11-13

Four problems one busy test-first project found, with `grouping: release` and 5–10 agent chats a day on one machine.

### Fixed
- **`worktree clean` removes worktrees whose work shipped in a release PR.** With `grouping: release`, ship squash-merges a release branch into main. An issue branch's tip then never becomes an ancestor of main, its branch stays on origin, and it has no merged PR of its own. So clean kept every such worktree as "still on origin (PR open?)", and one project reached 179 worktrees and a full disk. Clean now reads the recent merged PRs once per run. A worktree with nothing unsaved, unused for 24h, whose commit is in main or in a merged PR's head, counts as finished, whatever its branch on origin says. A merged PR's head that isn't here (a deleted release branch) is fetched as `pull/<n>/head`. This also covers per-issue PRs in repositories that keep merged branches.
- **`worktree clean` no longer resets a worktree's idle time.** Its `git status` could rewrite the worktree's index, which is the clock clean reads as "last used", so a worktree could keep looking freshly used. It now runs `git --no-optional-locks status`.
- **A nested `haam exclusive` no longer deadlocks the machine.** A command run through `exclusive` that calls `exclusive` itself (a check script that takes the lock for its heavy steps) used to wait for its own parent until the timeout, with every other chat queued behind it. A run started by the lock's holder now runs straight through. The holder exports `HAAM_EXCLUSIVE_HELD` to what it runs, and the holder's pid among the caller's ancestors also counts, for when the environment was cleared. `local-ci` gets the same.
- **Claude Code's own worktrees are cleaned when `worktree_dir` points elsewhere.** `.claude/worktrees` always counts as agents' worktrees.

### Added
- **`worktree clean --also <folder>`** treats the worktrees in an older folder as agents' for that run, for a project whose rules once had agents use a different place. `doctor` now warns about worktrees outside `worktree_dir`, names their folders and suggests the command.
- **Claims from chats that stopped.** `issue stale` lists claimed issues (`In Progress` or `claimed`) with no comment and no commit on their branch for N days. The new setting `stale_claim_days` is the owner's choice, 0 (off) by default. Above 0, `/next` releases those claims with `issue release <n> --stale`, which checks the quiet time itself, comments where the work is, and moves `In Progress` back to `Ready`, so the next chat picks the work up on its branch. At 0, `/next` only lists them for the owner, and `/triage stale` starts from the same list.

### Migration
- `haam.py update`.
- Optional: `settings --set stale_claim_days=7 --human` (or `/haam-settings`) to let agents free claims from chats that stopped.
- If agents ever made worktrees outside `worktree_dir`, run `doctor`, then `worktree clean --also <folder>` (plan) and again with `--apply`.

## [1.18.0] - 2026-10-30

### Added
- **`haam.py metrics`** (issue #9): the numbers to judge HAAM by. From the issues' own trail (labels, the skills' comments, closes), for the issues active in the last N days: time to Done (median, p90, by stream); time in each queue (idea → approved, approved → Ready, Ready → UAT plan, UAT plan → your verdict, pass → Done); reruns (issues that came back from your test); defects found in your test against bugs opened after a related issue was Done; revert commits on `main`; judge verdicts when `/judge` is in use. `--json` for the digest and spreadsheets, `--save` writes `docs/metrics/<date>.md`. GitHub Projects only for now; Linear says so and points at Linear's insights. Run it once before changing how HAAM runs, so there's a baseline.
- **Required board fields on create.** `required_issue_fields` in `haam.config.json` (set with `config --required-fields "Area,Kind,Code check" --human`): `issue create` refuses without those GitHub Projects fields. Epics use `required_epic_fields`, or the same list without `Code check`. `/idea`, `/bug`, `/epic` and `/haam-settings` say so.
- **Configurable worktree folder.** `worktree_dir` (default `.claude/worktrees`; e.g. `../connect-wt`). `worktree new|list|status|prep|clean`, `/work` and `doctor` follow it. Change with `settings --set worktree_dir=… --human` or `config --worktree-dir … --human`.
- **`HAAM:project-patch` blocks survive `haam.py update`.** Mark project-only skill or doc paragraphs with `<!-- HAAM:project-patch -->` … `<!-- /HAAM:project-patch -->` (optional name: `HAAM:project-patch:deploy`). When both the kit and the project changed the file, update folds those bodies into the kit version instead of a merge conflict.

### Fixed
- **`ci: off` drops the required `ci` check.** `github --apply` / `settings --apply` remove HAAM-managed checks the settings no longer want (and still add the ones they do). Before, switching to `off` left a dead `ci` requirement that blocked merges. Documented with the release-time full-check guidance.

### Migration
- `haam.py update`.
- If you use `ci: off`, run `settings --apply --human` (or `github --apply`) once so the ruleset drops `ci`.
- Optional: set `required_issue_fields` / `worktree_dir` for your board and machine layout.

## [1.17.0] - 2026-10-27

### Added
- **`exclusive` takes turns in order** (issue #5). Each waiter writes a ticket in `<common git dir>/haam-exclusive.lock.queue/`, and the lock goes to the oldest ticket whose process is still alive. Dead tickets are removed as they're found, and a waiter's own ticket goes when it gets the lock, gives up or is interrupted. A copy of `haam.py` from before tickets still takes the lock whenever it's free, so mixed versions keep working. Before, whoever polled first when the lock freed won, and one project saw a run give up after three hours without a turn.
- **A waiting heavy run can move to another machine** (issue #5). With `HAAM_REMOTE_RUNNER=<ssh host>` set on a machine (optionally `HAAM_REMOTE_REPO=<clone path there>`), a waiting `make …` run goes to that host as soon as the host's own lock is free:
  - the same commit, plus any uncommitted changes as a snapshot, is pushed to `refs/haam-remote/<id>` over plain ssh (ignoring a `core.sshCommand` that pins a GitHub-only key), and no local ref moves;
  - it runs through the host's own `exclusive`, in a temporary worktree, after `worktree prep` and `make setup`;
  - output and the exit code come back as if it ran locally;
  - the worktree and the ref are removed afterwards, whatever the result.
  Without the variable nothing changes. `AGENTS.md` §7 says so. Tests: `tests/test_exclusive.py`.

### Fixed
- **`Canceled` stays Canceled** (issue #4). Closing an issue as not planned used to lose to GitHub's built-in board workflow "Item closed → Status: Done", so rejected work showed as delivered. After the close, the tool waits briefly and sets Status to Canceled again. `github-project` and `TRACKER.md` tell you to turn that workflow off (`ship` already sets Done).
- **`capacity` reads the limits from `main`** (follow-up on #3). When the main folder has an older branch checked out (normal during `/test`), it no longer reports that branch's lower limits. A batch window or raised limit just written while the folder is on `main` still counts at once, before the commit.

### Migration
- `haam.py update`.
- On GitHub Projects boards: turn off **Item closed → Status: Done** (board → … → Workflows). Keep **Auto-add to project** on.

## [1.16.0] - 2026-10-22

### Added
- **The docs in seven languages.** Every doc people read (the process, setup and decision guides, onboarding, the templates, the product files, the PR template, the README) now comes in English, Spanish, French, German, Italian, Dutch and Portuguese. Choose one at install: `haam.py install --target . --language es` (`en`, `es`, `fr`, `de`, `it`, `nl`, `pt`). `/haam-setup` proposes the language you write to it in.
- **Agents write in the project's language.** `language` in `haam.config.json`: specs, assessments, issues, comments, UAT plans, PR descriptions and messages are written in it (`AGENTS.md` §10). Commands, labels, statuses, setting names, file names and code stay in English, so the tools, the board and CI work the same in every language.
- Translations live in `template/i18n/<language>/` at the same paths as the English files; each language has a `GLOSSARY.md` of the terms it uses. Agent instructions (`AGENTS.md`, `CLAUDE.md`, skills, reviewer prompts) stay in English: agents read English best, and one source keeps them identical everywhere.
- `tests/i18n_check.py` checks that every translation keeps the code blocks, inline code, link targets and headings of the English file. It runs in the test suite.

### Fixed
- **`haam.py linear --apply` creates all 14 labels.** It missed `claimed`, `mode:prototype`, `mode:epic-build` and `spike-ready`, which the skills use on Linear too. Linear projects: run `haam.py linear --apply` again to add them (it never deletes anything).
- Doc fixes found while translating: when the no-UAT lane auto-merges (`GATES.md`), the two settings that save Actions minutes (`GITHUB-SETUP.md` §8), the automation token's scopes (the adoption guide now matches `TRACKER.md`), where an assessment is committed (`LIFECYCLE.md`: on the issue's branch, no PR), the gates table's order in the test-first flow, and an outdated alternative in ADR 0001.

### Migration
- Nothing to do to stay in English.
- To switch an existing project: `python3 tools/haam/haam.py config --language es`, then the new kit's `update --target . --apply`. Docs you never edited switch to the new language; edited ones are kept as they are (translate those by hand or ask an agent).

## [1.15.1] - 2026-10-22

### Fixed
- **The board no longer moves issues a PR only mentions.** `sync-pr`, run by the tracker-sync workflow, moved every issue named in a PR (`Refs #N`, the title, the branch) to In Review when the PR opened, and to Deploying when it merged. Now:
  - **epics are left alone**, because their status follows their sub-issues;
  - **a docs-only PR moves nothing**, so an epic brief or a split spec no longer sends the epic and its Backlog slices to Deploying;
  - **neither does a spike branch**;
  - **only work being delivered moves:** In Progress to In Review when the PR opens, and In Progress, In Review or UAT to Deploying when it merges. An issue mentioned for context, in Backlog or Ready say, stays where it is.

### Migration
- `haam.py update` (the fix is in `tools/haam/haam.py`; the workflow's comments changed too).

## [1.15.0] - 2026-10-21

Room for agents to build big pieces fast, with a guard on what reaches users.

### Added
- **`/spike`: build it to find out.**
  - **What it does:** an agent builds a throwaway working prototype of an idea or a Backlog feature on a `spike/` branch, with no spec, no PR and no size limit. Stand-alone code goes in `prototypes/<slug>/`. Its notes say how to try it, what was learned, which production files it changed, and what doing it properly would take.
  - **Limits:** a prototype never changes protected areas or adds workflows, and uses only test or sandbox keys.
  - **How you start it:** type `/spike <ID>`, or choose `prototype` in `/triage` (label `mode:prototype`). `/work ideas` then builds a prototype instead of writing an assessment, and `/work specs` does the same for a Backlog feature before its spec. Claims use `issue claim --for spike`.
  - **How you judge it:** `/test` lists prototypes to try (label `spike-ready`). Before running anything, it shows you the protected files and new dependencies the prototype changes, and the commands it will run.
  - **What you decide:**
    - `discard`;
    - `change: <what>`: the agent carries on on the same branch;
    - `rebuild`: spec it and build it fresh;
    - `keep`: spec it and build from the prototype's commits, behind a feature flag that's off by default, with a follow-up issue to turn it on.
- **Epic build mode.** When you approve an epic, `/decide` offers the label `mode:epic-build` (`/triage backlog` too).
  - `/work epic <ID>` then has one lead agent build every Ready slice on one branch named after the first slice, in the brief's order. It can hand independent slices to sub-agents. Other chats leave those slices alone.
  - It posts a checkpoint on the epic after each slice, and follows a redirect only from the product owner.
  - You test the whole feature once, from one plan. One PR, labelled `epic-build`, carries every slice, and the AI reviewer reviews it slice by slice. The 400-line target applies per slice. It works with test-first; with checks-first or release grouping, the slices go as an ordinary batch.
- **What counts as production code:** `production_paths` minus `non_production_paths` in `haam.config.json`. By default that's everything except prototypes, tests and docs.
  - `haam.py production` lists the production files a branch changes.
  - `config --production`, `--not-production` and `--remove-not-production` change the list. They're the owner's settings, so they need `--human`.
- **Prototypes never merge.** The release gate refuses `spike/` branches (in any case) and PRs with files under `prototypes/`, whatever their labels, an override included. `publish` refuses spikes. Kept prototype code never takes the no-UAT lane: the gate looks for `spike:` commits. The AI reviewer blocks production code that imports from `prototypes/`, and a flag-gated change whose flag isn't off by default.
- **Labels:** `mode:prototype` and `mode:epic-build` (the owner's decisions; agents need `--human`), `spike-ready` (issues) and `epic-build` (PRs).
- `DECISIONS.md` §8, *How much freedom agents get*. `/haam-setup` and `/haam-settings` cover the production paths. G1 accepts a prototype's notes in place of an assessment.

### Migration
- `haam.py update`, then merge the updated `gates.yml` and `.github/review/REVIEWER.md`.
- GitHub Projects: `haam.py github-project --apply` and `haam.py github --apply` add the new labels. Linear: create them (`LINEAR-SETUP.md` §3).
- Optional: narrow production code to your real folders with `config --production "src/**,…" --human`.

## [1.14.0] - 2026-10-21

Help a new team make the right choices.

### Added
- **`docs/setup/DECISIONS.md`, the decisions guide.** It covers every choice a team makes when it adopts HAAM, in order, each with a recommendation and when to choose otherwise:
  - setting up GitHub: each person's account, an organization with two owners, the GitHub CLI, and no separate accounts for agents;
  - which GitHub plan gives which gate, and what to do without it;
  - the reviewers' Claude access;
  - GitHub Projects or Linear, side by side;
  - who's who;
  - every setting, with its cost or risk;
  - how to size the limits;
  - what to protect, as a checklist by area with typical paths;
  - shared test resources.
- **`haam.py settings --recommend`.** It suggests the limits from the number of builders (`--builders`), the chats each runs (`--chats`), and the owner's testing hours and sittings a week (`--testing-hours`, `--sittings`). `max_in_uat` comes from what you can test in one sitting. `max_open_prs` comes from the agent chats running at once, plus the queue in checks-first. Optional `--minutes-per-test` and `--changes-per-chat` refine it, and bad numbers are refused. It warns when the agents will produce more than you can test, and gives the command that applies its numbers. It changes nothing itself.
- **`/haam-setup` is now a guided walk through the decisions.** It checks accounts and the GitHub plan first, explaining what the plan allows. Then it asks in four short rounds (who and where, how work flows, limits, what to protect), with a recommendation per question. For what to protect, it proposes real paths from the code, area by area. `/haam-settings` uses the same guide and `--recommend`.

### Fixed
- **Deploy approvals on private repositories need GitHub Enterprise Cloud.** On Free, Pro and Team, required reviewers work only on public repositories ([GitHub docs](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments)). The tool's messages and the README said Team was enough.

## [1.13.0] - 2026-10-21

Capacity that fits test-first and batch testing (issue #3).

### Changed
- **`capacity` counts only what costs CI or waits on you.** `max_open_prs` counts ready PRs. Drafts and docs-only PRs (epic briefs, split specs, assessments, ADRs) are listed apart and never hold work. In one project, 15 of 16 open PRs were docs and drafts, which held every agent while only one PR needed the owner.
- **The UAT queue is the main limit in test-first**, because it is how much you can test. `capacity` shows it first, along with the breakdown of ready, draft and docs-only PRs.
- **The limits come from the owner's copy of `haam.config.json` in the main folder**, so a change counts at once for every agent chat on that computer, whatever worktree it's in.

### Added
- **Batch window:** a temporary raise of the limits that ends by itself after its last day. Use `config --max-in-uat 30 --until 2026-10-27 --human`, or `settings --set max_in_uat=30 --until … --human` in `/haam-settings`. `config --end-batch-window --human` ends it early. A weekend of agent work no longer leaves the guard off.
- **`haam.py overlap --files <paths>`** lists the branches waiting for your test that change the same files. `/next` uses it to prefer work that won't collide with them. When every candidate overlaps, it takes the top one and marks it `test and ship after <ID>`, and `/test all` keeps that order. Overlapping branches waiting together end in merge conflicts after the first one merges.
- **"pass all verified":** a UAT plan's *Agent pre-check* can say *Fully verified by the agent: yes*, with evidence for every acceptance criterion. This is only for changes that need no one's eyes, hands or judgement: tests only, text that matches the spec word for word, logic fully covered by tests. It never applies to protected areas or rework. `/test all` lists those items first and passes them on one reply, so the sitting goes to device, visual and judgement checks. Each pass is recorded on the exact commit the agent verified.

## [1.12.0] - 2026-10-21

### Added
- **`/work specs`, and `/spec` with no ID.** Both take the highest-priority Backlog feature with no spec yet that no other chat has claimed, so you can keep one chat writing specs while others build. Before, `/spec` needed an issue number, and `/work` wrote specs only when nothing was Ready to build and no bug was waiting.
  - `/next` (and `/work`) now say exactly what each filter takes: `bugs`, `features` (Ready features, then specs), `specs`, `ideas`.
  - "No spec yet" now also leaves out specs that are waiting for the owner's approval.

### Fixed
- **A capacity hold no longer stops specs and assessments.** They open no PR and add nothing to the owner's test queue. The hold still stops new builds.
- **Agents no longer assess an epic you haven't shaped.** `/work ideas` used to pick up an epic straight after `/triage group`, before it had a brief. Now `/next` skips an epic with no brief in `docs/epics/` (on `main` or in an open docs PR), and `/assess` stops and suggests `/epic` first, unless you asked for the assessment anyway. `/next` lists such epics among the things waiting for you.

## [1.11.0] - 2026-10-21

### Added
- **The board's own fields from any agent.** `haam.py issue create … --field NAME=VALUE` and `issue edit <n> --field NAME=VALUE` set the fields a project adds to its GitHub Projects board, such as Area, Team, Estimate, Due date or Sprint. Before, only Status and Priority could be set.
  - It works for every kind of field you can add yourself: single select (by option name, in any case), text, number, date (`YYYY-MM-DD`) and iteration (by title, or `@current` for the one running today). An empty value clears the field.
  - The field and value are checked against the board first, so a typo is refused, with the valid options, before the issue is created.
  - `issue fields` lists the board's own fields and their options. `issue view` shows their values, and `issue list --field Area=Billing` filters by one.
  - Status and Priority stay with their own commands and rules. Fields GitHub fills itself (reviewers, linked PRs…) are refused.
  - `/idea` and `/bug` set the fields the report clearly answers, and `/triage` sets those the owner gives.

## [1.10.0] - 2026-10-20

### Added
- **`haam.py exclusive "<who>" -- <command>`: parallel chats take turns on a machine-wide test resource.**
  - The problem: every chat has its own worktree, but some test runs use something the whole machine shares, such as a local database the tests clone, a simulator or a device. Two chats running them at once break each other, and the failure looks like a broken change.
  - It takes a lock in the repository's common git directory, which every worktree shares, and says who holds it and since when. It also waits until no other heavy run shows in the process list for a quiet spell (`--quiet`, default 10 s), for runs that don't use the lock. Then it runs the command, returns its exit code and releases the lock on any exit, Ctrl-C and kill included.
  - It never waits for itself: its own process group, its ancestors and any other `haam.py exclusive` (the shell around it included) don't count. A lock left by a run that died is taken over. After `--timeout` minutes (default 60) it gives up with exit code 124, and nothing has run.
  - **`heavy_runs`** in `haam.config.json` says what counts as a heavy run: regular expressions matched against the process list, e.g. `"make (check|test-integration)"`. It is empty by default, so nothing waits. Set it with `config --heavy-run "<pattern>"` (or `--clear-heavy-runs`).
  - Agents run their heavy commands through it (`AGENTS.md` §7, `/build`), and with `heavy_runs` set, `local-ci` takes its turn too.

### Fixed
- `worktree clean` (and the `after-ship` tidy-up) keeps any worktree a program is still running in, such as an agent chat or a terminal. Before, a chat's worktree with nothing of its own (for example detached at `main`) could be removed under it once it looked idle.
- `worktree clean` read a worktree's last use after running `git status` in it, which can reset that time, so "unused for 24h" worktrees were sometimes kept.

### Migration
- `haam.py update`. If your tests share a machine-wide resource (a local database, a simulator, a device), list those runs: `haam.py config --heavy-run "<pattern>"`, then commit `haam.config.json`.

## [1.9.1] - 2026-10-19

### Fixed
- **Two chats no longer assess or specify the same issue.** Only building had a claim. `/assess` just moved the issue to Discovery and `/spec` left it in Backlog, and every agent chat runs as the same GitHub user, so the assignee couldn't tell them apart.
  - `haam.py issue claim <n> --for assess` (sets Discovery) and `--for spec` claim the issue with the new label `claimed`. Another chat's claim, status move or build is refused until it's released.
  - Every claim comment carries a claim id. Right after claiming, the tool re-reads the comments: if another chat's claim landed a moment earlier, the later one withdraws. This also closes the same gap for builds.
  - New `haam.py issue release <n> --claim <id> [--status Decision]`: `/assess` and `/spec` release the claim once their file is pushed, and `/build` hands an issue back if it stops before the PR. Without the id it needs `--human` (`/triage stale`, `/test`).
  - `/next` skips claimed issues; `/triage stale` lists assessments and specs claimed with no activity for a day.
  - On Linear, AGENTS.md §6 describes the same protocol by hand (label `claimed`, claim id, re-read).

### Migration
- `haam.py update`. On GitHub Projects, `haam.py github-project --apply` adds the `claimed` label (the first claim also creates it). On Linear, create a `claimed` label in the team.

## [1.9.0] - 2026-10-19

The product owner decides how HAAM runs.

### Added
- **`/haam-settings`** (human-only). It walks the owner through every setting: what it does, each option's trade-off, a recommendation based on the project's own numbers (Actions minutes, the UAT queue), and combinations that undo each other's safety. It applies what they choose and syncs GitHub.
- **`haam.py settings`**: `[--explain]` shows the settings, `--set key=value` changes one (validated, saved in `haam.config.json`), and `--apply` syncs GitHub: repository variables, required checks, production approval.
  - Changing settings needs `--human` and refuses in an agent's worktree, as `ship` does: they're the owner's choice. `AGENTS.md` says so.
  - `ci-settings` still works and maps onto it. An existing own runner (set up before 1.9.0) is adopted, label included.
- New settings, defaults first:
  - **`ci`**:
    - `every-pr`;
    - `local`: `make check` (and `make audit`) on the owner's computer on a clean copy of the PR's commit, posted as `ci-local`, which becomes the required check. `ship` runs it automatically. New `haam.py local-ci`.
    - `off`: the secret scan still runs on every PR.
  - **`nightly`**: `on` | `off` (the full check and dependency audit on main).
  - **`review`**: `github` | `local` | `protected-only` (only PRs changing protected areas get the AI reviews, decided from the files and the base branch's `protected_paths`) | `off`.
  - **`uat`**: `owner-decides` (the `uat:skip` lane) | `always` (no lane) | `bugs-skip` (`/triage` marks bugs `uat:skip` by default; the gate still only trusts the owner's mark, and protected areas never take the lane).
  - **`grouping`**:
    - `per-issue`;
    - `per-epic`: agents always batch an epic's items;
    - `release`: no PR per change. `publish` records the owner's pass. `ship --all` (or `ship <IDs>`) merges every passed change into one fresh branch from main and opens one release PR. Each change's tested commit is listed in the release PR; changes that conflict or moved after their test are left out with a reason. The checks and AI reviews run once, then it merges, deploys once, closes every issue and deletes the merged branches.
  - **`deploy_approval`**: `each` | `automatic` (deploys start on merge: the production environment has no required reviewer).
  - **`runner`**: `github` | `self-hosted` (now stored in the config too).
  - **`worktree_cleanup`**: `after-ship` (each ship tidies agents' worktrees that are merged or abandoned with nothing unsaved) | `manual`.
  - Limits: **`max_review_rounds`** (2) and **`max_pr_lines`** (400) join `max_open_prs` and `max_in_uat`. Agents follow them (`AGENTS.md`, `/build`).
- The no-UAT lane auto-merges only when CI and both AI reviews run on GitHub (`ci: every-pr`, `review: github`). With anything less, the owner ships those PRs.
- With `grouping: release`, running `ship` again carries on with the same release PR (after exit 2 or 3, `--live` included) rather than building a second one. `ship --all` then also ships the other ready PRs (no-UAT, overrides). A merged change's branch is deleted only if nobody pushed to it since. `release` can't be combined with `flow: checks-first`.
- `local-ci` runs `make setup` first, with the local files from `.worktreeinclude`.
- A release that failed its checks, was closed, or whose branch changed no longer blocks the next one. `ship --abandon-release` closes it (or `ship` does it by itself when the PR was closed or moved), keeps every other pass and builds a fresh release next time. `test-failed` takes a change out of the next release. Passing a change again while it's in an open release is kept for the next release, not lost.
- `config` refuses to change `--flow`, `--deploy`, `--protected`, `--unprotected` or the limits on an existing project without `--human`, or from an agent's worktree. `github --apply` takes `ci` and `deploy_approval` from `main`'s `haam.config.json`, not the working copy, and says when they differ.
- `settings --apply` reports what it couldn't change (`failed` in `--json`) instead of counting it as applied, so running it again retries.

### Migration
- `haam.py update`, then merge the updated workflows (`ci.yml`, `security.yml`, `review.yml`, `gates.yml`).
- Nothing changes until you choose: the defaults are today's behaviour, except `worktree_cleanup`, which is now `after-ship`. Type `/haam-settings` to go through them.

## [1.8.1] - 2026-10-19

Two fixes found while updating a real project to 1.8.0.

### Fixed
- **The no-UAT lane no longer trusts a label to keep protected areas out.**
  - The gate now checks the files a PR changes against `protected_paths` in `haam.config.json`, read from `main`, not from the PR.
  - When any of them is touched, it adds `human-review`, explains why on the PR, and keeps the lane closed, whatever the labels say.
  - The defaults cover agent and CI configuration. Add the project's own areas with `haam.py config --protected "src/auth/**,db/migrations/**"`; `/haam-setup` asks for them.
  - A file moved out of a protected folder counts by its old path too. A PR with more than 3,000 files (GitHub lists no more) counts as protected.
  - Patterns: `**` any folders, `*` within one folder; a plain name (`src/auth`) or a trailing `/` means the whole folder, and a leading `./` is ignored. `config --protected` warns about a pattern that matches no file.
  - New `haam.py protected` lists the protected files a branch changes, so agents know before opening the PR. It fails rather than reporting "clean" when it can't compare with the base.
  - This means a kit update never takes the lane: it changes agent configuration, so you review and ship it yourself.
- **The first PR after a kit update no longer fails its reviews.** The reviews read their instructions from `main`, which still had the old wording ("post your comment yourself"), and that's now refused. The workflow now tells the reviewers how to report: write the files, never post. That works with any version of the instructions.

### Migration
- `haam.py update`, then merge the updated `gates.yml` and `review.yml`.
- Add your protected areas: `haam.py config --protected "<patterns>"`, then commit `haam.config.json`. Until then the gate uses the defaults.

## [1.8.0] - 2026-10-19

Fewer merges and deploys for the product owner.

### Added
- **No-UAT lane** for changes the owner can't meaningfully test, such as a kit or config update, a dependency bump, an invisible refactor or CI. The owner marks the issue `uat:skip`, once, in `/triage` (new *UAT* column) or by saying "spec approved, no UAT".
  - The agent skips `/uat` and opens the PR straight away, labelled `uat:skip`.
  - `release-gate` passes once every issue the PR is for (title and branch, never the description) is an open issue, not a PR, carrying the owner's label.
  - On GitHub Projects the gate turns on auto-merge, so the PR merges by itself when CI and both AI reviews pass. This uses `HAAM_PROJECT_TOKEN` (now with the `repo` scope), because a merge by the workflow's own token wouldn't start the deploy.
  - The gate re-checks when the owner adds or removes `uat:skip` on an issue, or the PR's title changes, and turns auto-merge off again when the lane no longer applies.
  - On Linear the gate can't read the issue: it trusts the PR label but never auto-merges, so the owner ships it. No auto-merge either when the AI reviews run on the owner's computer (`HAAM_REVIEW=local`), since those results aren't tamper-proof.
  - Never for PRs labelled `human-review`.
  - Agents can't add `uat:skip` to an issue: `issue label` and `issue create --label` refuse it without `--human` (and now refuse `agent-ready` in `create` too, which they didn't before).
- **`/test all`**: tests everything waiting in UAT in one sitting, then asks once to ship what passed.
- **`ship --all --human`** (or `ship 12 13 14 --human`): one production deploy for many changes.
  - It merges every PR that passed UAT or is in the lane, and includes merged ones still waiting to deploy.
  - It waits for the deploy run of the newest merge, cancels the older waiting runs, approves that one deploy, then closes every issue.
  - If any PR's checks are still running, it deploys nothing yet (exit 2) so it stays one deploy.
  - `--all` needs GitHub Projects; on Linear, list the issues.
- **Every `ship` deploys what's waiting.** A merged change whose deploy run is waiting for approval (a lane merge, or one approved nowhere) no longer blocks the next deploy: `ship` cancels that older waiting run, approves the newest (it contains both), and closes every issue in Deploying that went out with it. If any deploy that includes the change succeeded, it's live, even if a later one failed. A deploy run someone cancelled stops `ship` with a clear message instead of waiting. Only deploy runs on the default branch count.
- `github --apply` allows auto-merge on the repository.

### Fixed
- `issue create` (and any first status or priority change) no longer fails with "Content already exists in this project" when the board's own Auto-add workflow puts the issue on the board first. It uses that card and sets the fields.

### Migration
- `haam.py update`, then:
  - `haam.py github --apply` (allows auto-merge and adds the `uat:skip` label);
  - `haam.py github-project --apply` (GitHub Projects) or `haam.py linear --apply` (Linear) for the issue label.
- Merge the updated `gates.yml`.
- For auto-merge, the repository needs the `HAAM_PROJECT_TOKEN` secret (`docs/process/TRACKER.md`; Linear projects too). Without it, lane PRs wait for your `ship --all`.

## [1.7.2] - 2026-10-19

Fixes found while updating a real project from 1.2.0 to 1.7.x.

### Fixed
- **`/override` now satisfies the gate.** The skill posted `OVERRIDE (Level 1, skip UAT) by …: <reason>`, which `gates.yml` didn't accept (it wants a comment starting `OVERRIDE:`) and which didn't even start a gate run, so the gate stayed red. The skill now posts `OVERRIDE: <reason> (Level 1, skip UAT, by @user)` before adding the label; the gate also accepts the older wording (`OVERRIDE (…) by @user: <reason>`, capitals only, so an ordinary comment that starts "Override …" doesn't count). A test checks the skill's comment against the gate's own pattern.
- **`/override` works on a PR with no issue** (a kit update, a config change): `/override PR <number> "<reason>"` skips the issue comment and the follow-up issue.
- **The AI review always leaves its comment.** The reviewer used to post the comment itself, and that could be refused (long comments), leaving "Changes requested: see PR comment" with nothing to read. The reviewer now writes `review-comment.md` and the workflow posts it with the verdict (approvals too). Changes requested with no comment is reported as an `error` (re-run), not a `failure`. The security review on the Claude plan token works the same way (`security-comment.md`). Neither session can post comments any more.
- **`dev --apply` no longer switches off a repository's own git hooks.** `core.hooksPath` (shared by every worktree) made git ignore `.git/hooks`. If a clone has hooks of its own, the secret scan is now chained from `.git/hooks/pre-commit` instead, and a clone already switched the old way is moved over (your `.git/hooks/pre-push` and others run again). A `pre-commit` of your own is never edited: the tool prints the one line to add (it does nothing on branches without the kit), and leaves `core.hooksPath` alone until you have, so a scan that's on stays on. `make hooks` also restores the scripts' executable bits, as before. New `haam.py hooks [--apply]`; `make hooks` uses it; `doctor` warns when the old setting is hiding hooks.
- **`.mcp.json` removed by the project stays off:** the settings merge no longer switches its servers back on in `.claude/settings.json` (GitHub-tracker projects were fixed in 1.7.1).
- **`tracker-sync` no longer starts a runner for a PR closed without merging.**

### Changed
- `max_open_prs` and `max_in_uat` default to 10 (were 5 and 3). `capacity` lists the PRs and UAT issues it counted (`--list`, and always when it holds work) and says how to make room.

### Migration
- `haam.py update`, then `make hooks` (or `haam.py dev --apply`) once per clone.
- Your `haam.config.json` keeps the limits it already has: raise them with `haam.py config --max-open-prs 10 --max-in-uat 10`.
- **Moving from checks-first to test-first (1.7.0):** PRs opened under checks-first (drafts, red, blocked, or waiting for UAT) still count towards `max_open_prs`. Close the ones that are stale, red or untested: in test-first, `/test` and `publish` work from the branch, so closing a PR loses nothing, and the PR opens again after your pass. `haam.py capacity --list` shows what's counted.

## [1.7.1] - 2026-10-18

Two fixes reported from a project running v1.7.0.

### Fixed
- **No Linear connection on GitHub-tracker projects.** The settings merge kept re-adding `linear` to `enabledMcpjsonServers` in `.claude/settings.json` (and the Linear server to `.mcp.json` / `.cursor/mcp.json`) on every update, even after the project removed it. Now, when `"tracker"` is `github`, the kit's Linear entries are never installed or merged. `config --tracker github`, `agents` and `update` also take out what an earlier version added; a file that held only the Linear server is removed (and comes back if the project later switches to Linear), and the project's own servers, including one it calls `linear`, are kept and stay switched on. `agents` no longer asks GitHub-tracker projects to sign in to Linear.
- **The security review runs on the Claude plan token.** With only `CLAUDE_CODE_OAUTH_TOKEN` (no `ANTHROPIC_API_KEY`), `security-review` used to stay red. Now a Claude session follows the new `.github/review/SECURITY-REVIEWER.md` and reports the number of findings. With an API key, Anthropic's security review action runs as before. One secret, either one, runs both reviews; `github` and the setup docs say so.

### Changed
- Both AI reviews read their instructions (`REVIEWER.md`, `SECURITY-REVIEWER.md`) from the base branch, not from the PR, so a PR can't rewrite its own review rules (the first PR, before the kit is on `main`, uses its own copy). A `review-verdict.txt` or `security-findings.txt` committed in the PR is deleted before the review, so it can't stand in for one.
- README, `SECURITY.md` and the lifecycle say either secret works.

### Migration
- `haam.py update`. On GitHub-tracker projects it removes the Linear connection the earlier versions added. Merge the updated `review.yml` and the new `SECURITY-REVIEWER.md`.

## [1.7.0] - 2026-10-18

### Added
- **Test-first flow** (the new default, `"flow": "test-first"`): the owner tests a change before any pull request exists, so only tested work reaches GitHub's checks.
  1. The agent builds, runs `make check`, writes the UAT plan and release note, and pushes its branch (free: branch pushes start no workflows). It opens no PR.
  2. The owner's `/test` checks out the agent's branch (`checkout-pr` now falls back to the branch when there's no PR, local or pushed).
  3. On `pass`, **`haam.py publish <ID> --human`** pushes exactly the tested commit and opens the PR labelled `uat-passed` (`--also` for a batch); the checks and reviews run once, on that commit. On `ship`, `ship` merges it as before.
  4. A failed test costs no Actions minutes. A failed check sends the issue back to the agents (`uat-failed`), and changed code is always tested again (`publish` and `ship` refuse anything else).
- `config --flow test-first|checks-first`. Checks-first keeps v1.6.0's order (draft PR, checks, then the owner's test).
- **A pass belongs to the tested commit.** `publish` records it on that commit as a `uat` status; `gates.yml` now also watches pushes to drafts that carry `uat-passed`, and removes the label when a push brings code that wasn't tested (in both flows); one gate run per PR at a time. So a later agent push can't be merged by hand in GitHub on the strength of an old pass. `publish` also checks the PR it opened points at the tested commit, and `ship` puts back a label the gate removed in a race when the head is still the tested commit.
- **`haam.py test-failed <ID> --human`** (`/test` and `/uat-result` on a fail): marks the tested commit's `uat` status as failed and removes `uat-passed` from an open PR, so an earlier pass of that commit can't be reused.
- `checkout-pr --branch <name>`; `publish --label <name>` (Linear: `human-review`); `capacity --in-uat N` (Linear: the agent counts the UAT items).

### Changed
- `/build`, `/uat`, `/test`, `AGENTS.md`, the lifecycle, the gates and the product manager guide describe both orders; in test-first G4 comes before G3.
- During rework on an open PR, agents turn it back into a draft before pushing, so their fixes don't start the checks until the owner has tested them.
- Finding the branch to test: GitHub's branches win over ones only on this computer (the push is the hand-over; leftovers and differences are reported), deleted remote branches are pruned, spike branches never count, Linear's `user/app-12-…` names are recognised, and a batch's branch is found from any of its issues through the ``branch `…` `` in the claim or UAT comment. `publish` covers the whole batch (the issue the branch is named after comes first), reads `--also` before pushing anything, and on Linear prints the tracker steps to do.
- `ship` waits for the checks of a just-opened PR to start, and for the gate to re-run after a label change, for up to 5 minutes after the PR's last update (so re-running `ship` doesn't restart the clock), instead of stopping.
- On a PR that already exists, `publish` adds the labels before marking it ready, and turns it back into a draft if its head turns out not to be the tested commit.
- `/uat-result pass` in test-first opens the PR through `publish`; the claim and UAT comments write the branch in backticks.

### Migration
- `haam.py update`. Projects get test-first by default; to keep the previous order, `haam.py config --flow checks-first`.
- Merge the updated `gates.yml` (it needs `pull-requests: write` to remove a stale label).

## [1.6.0] - 2026-10-18

Spending far fewer GitHub Actions minutes per pull request.

### Added
- **Draft first, check once.** Agents open PRs as drafts and push freely; CI, the secret scan, the dependency audit, both AI reviews, the UAT gate and the board sync skip drafts. When the change is complete (code, tests, UAT plan, release note, rebased), the agent marks it ready (`gh pr ready`) and everything runs once. Each round of review fixes goes in one push.
- **`haam.py ci-usage [--days 7]`**: where the minutes went, by workflow, job, trigger and day (every attempt, rounded up per job; macOS counted 10x, Windows 2x; own runners shown separately).
- **`haam.py ci-settings`**, two switches stored as repository variables the workflows read:
  - `--review local`: the AI reviews run on the owner's computer instead of in Actions. `haam.py review <ID>` checks out the PR's commit cleanly, gathers the diff, the PR description and the spec-approval check itself, and starts two fresh agent sessions that can only read files (`claude -p` with Bash and edits disallowed, or `"review_command"` from `main`'s `haam.config.json`), using the review instructions from `main`, not the PR's branch. The tool posts their comments and the `ai-review` and `security-review` statuses on that exact commit (and refuses if the PR moved meanwhile). On GitHub the review job just shows *Waiting for the local review*; PRs labelled `human-review` are always reviewed on GitHub. Trade-off: the result is no longer tamper-proof, since the building agent starts the review and anything using the owner's login could post a pass.
  - `--runner self-hosted` (private repos only; refused if the repository can't be confirmed private): every job except the deploy runs on your own machine (`runs-on: ${{ vars.HAAM_RUNNER || 'ubuntu-24.04' }}`).
- Batches cover an epic's small features with approved specs as well as its bugs: one branch, one PR, one CI run, tested together.

### Changed
- `/build` writes the UAT plan and release note before marking the PR ready, so `/uat` no longer pushes (which re-ran everything).
- The secret-scan job reuses gitleaks if the runner already has it.
- The board and Linear move an issue to In Review when its PR is marked ready, not when the draft opens.
- Setup (`/haam-setup` Phase 6), `GITHUB-SETUP.md` §8 and the product manager guide §10 explain the cost switches.

### Migration
- `haam.py update`. Nothing else is required: drafts and the new triggers work straight away.
- Optional: `haam.py ci-usage` to see your spend; `haam.py ci-settings --review local --apply` and/or `--runner self-hosted --apply`.

## [1.5.0] - 2026-10-17

Fixes from running HAAM on a real project with several agent chats in parallel.

### Safety
- The Claude Code secret hook scans the folder the commit happens in (the agent's worktree, or the folder named by `git -C` / `cd … &&`), not always the main folder. It used to block commits over unrelated files and miss what a worktree was committing.
- New rulesets let admins bypass only when merging a pull request, never by pushing straight to `main` (agents work under a human's login, often an admin's). `github` warns if an existing ruleset still allows "always".
- `github --apply` no longer overwrites an existing ruleset: it adds only what HAAM needs (missing rules and required checks), keeps the project's own settings and shows what it will change. `--reset` restores HAAM's defaults.
- `issue status` refuses to move an issue that's In Progress for another chat, unless this chat is on the issue's branch (or the batch branch named in the claim), or the human asked (`--force`, or `--human` inside a human-only skill).
- Because the spec now ships in the code's PR, the "spec approved" comment records the approved commit, and the reviewer agent blocks any later change to the spec.
- `ship` refuses to run inside an agent's worktree: only the owner's own chat ships. `AGENTS.md` and `/work` say so.
- `/test` and `checkout-pr` no longer suggest `git stash` (all worktrees share one stash list).

### CI cost
- `ci.yml`: docs-only PRs pass in seconds; `make check` gets the changed files in `$CI_CHANGED_FILES` so a project can run only the parts a PR touches; no run after every merge to `main`, a nightly full run instead.
- `security.yml`: the dependency audit skips docs-only PRs and runs nightly on `main`.
- `review.yml` no longer starts a runner for every label added; `gates.yml` only for code pushes, the two gate labels and override comments.
- `tracker-sync.yml` no longer runs for every new issue: the board's free "Auto-add to project" workflow does that (setup step), and `issue create` adds its own.
- New rulesets don't require branches to be up to date before merging (which re-ran CI on every open PR after each merge).
- Assessments and specs are committed on the issue's own branch, without a PR, and ship with the code in one PR. Epic briefs and split specs still get a (now cheap) docs PR.
- Dependabot: monthly, grouped, at most 2 open PRs per ecosystem.
- `haam.py capacity` and new config `max_open_prs` (default 5) and `max_in_uat` (3): `/next` holds new work when either is reached. Bots' PRs (Dependabot) don't count.

### Changed
- `"deploy": "manual"` in `haam.config.json` (`config --deploy manual`): `ship` merges, then exits 3 (waiting for the human) until the owner deploys and says `live` (`ship --live`), which closes the issue.
- Batch an epic's bugs: `/next` offers them as one item, `/work epic <ID>` takes them; one branch, one PR titled `#12 #13 #14: …`, and `ship` closes them all.
- `doctor` and `github` accept `CLAUDE_CODE_OAUTH_TOKEN` for the AI review (`review.yml` passes it); the security review still needs `ANTHROPIC_API_KEY`.
- On plans that don't allow required reviewers on private repos, `github` creates the production environment without them and explains why, instead of failing with HTTP 422.
- Workflows run on `ubuntu-24.04` (not `ubuntu-latest`), and every job has a time limit.
- `/build` runs `worktree prep` first in a worktree (local files like `.env`), and `worktree prep` reports whether the git secret hook is on.

### Updater
- `install` and `update` only make the kit's own scripts executable, never the project's.
- Kit files hidden by the project's `.gitignore` (e.g. `**/build/` hiding `.agents/skills/build/`) are re-included by a small block kept at the very end of `.gitignore` (so it wins over later rules), restored if missing, and reported; `doctor` checks for them.
- `github` leaves an existing ruleset alone if it can't read it (instead of replacing it).

### Migration
- `haam.py update`. Then run `haam.py github` (plan): it shows what it would add, and warns if your ruleset lets admins bypass "always" or requires up-to-date branches. Change those in the ruleset (or `github --apply --reset`).
- GitHub Projects: turn on the board's **Auto-add to project** workflow (board → Workflows).
- If you deploy by hand: `haam.py config --deploy manual`.
- If `make check` can run parts of the project separately, have it read `$CI_CHANGED_FILES`.

## [1.4.0] - 2026-10-17

### Added
- **`/test`** (human-invoked): the product owner's one command for testing and shipping. It picks the oldest change waiting in UAT, puts it on this machine and starts the app, shows a short checklist, then:
  - **`pass`** → asks *"Ship it?"*; on **`ship`** it merges, approves the production deploy on the human's behalf, waits for it, runs the smoke check and closes the issue.
  - **what went wrong** → records it on the issue, labels it `uat-failed`, sends it back to Ready, and (in Claude Code) starts a worker on the fix straight away. Agents take `uat-failed` items first; the fix comes back to `/test`.
- `haam.py checkout-pr ISSUE` / `--back`: put an issue's PR on this machine to test (detached, so agents' worktrees aren't disturbed; refuses over unsaved work).
- `haam.py ship ISSUE --human`: merge exactly the commit the human tested once every check (including `release-gate`) is green, approve the waiting `production` deploy, wait, close the issue, and say when it was the last issue in its epic. Exit code 2 means "not finished, run again"; it stops (exit 1) on failing checks, merge conflicts, a changed PR or a failed deploy. `--merged-only` (used by `/release`) never merges. Docs-only changes skip the deploy wait.
- `docs/changes/<FILE-ID>.md`: one release note per change, added by `/uat`, so parallel PRs never conflict.
- New issue label `uat-failed` (GitHub and Linear).

### Changed
- `/uat` adds the release note on the PR branch, so it ships with the change; `/release` now only finishes changes merged some other way (`ship --merged-only`).
- Test results are recorded as comments on the issue and the PR, not commits, so recording a result never changes what was tested. The UAT plan's Results table is gone.
- `/uat-result fail` sends the issue back to Ready with `uat-failed` (it used to go to In Progress, assigned); `/next` takes `uat-failed` items first; `/build` reworks them on the same branch and PR and runs `/uat` again.
- `AGENTS.md`: agents may merge and approve the deploy only through `ship --human`, inside `/test`, after the human said `pass` and `ship` (`/release` uses `--merged-only`, which never merges).
- The product manager guide has a new §2a, "Testing a change: the whole loop".

### Migration
- `haam.py update`, then add the `uat-failed` label: GitHub Projects `haam.py github-project --apply`; Linear `haam.py linear --apply` (in your terminal). From now on, test with `/test`.

## [1.3.0] - 2026-10-16

### Added
- **Product manager guide** (`docs/process/PRODUCT-MANAGER.md`), for humans: what only the product owner does, a daily, weekly and monthly rhythm, how to triage (four questions and the possible outcomes), priority levels with tests, a bug impact × reach matrix, value/confidence/size for ideas, healthy queue sizes, and how to do each step with an agent, directly in GitHub Projects or directly in Linear. With checklists.
- **`/triage [inbox|backlog|stale]` skill** (human-invoked): the agent reads the inbox, the backlog or stuck work, proposes stream, priority and next step for each item in one table, and applies only what the product owner confirms, with a comment on each item.
- GitHub Projects setup lists a **Triage** saved view; Linear setup points to Linear's Triage inbox.
- **Epics**: a parent issue labelled `epic` groups the issues of one feature (GitHub sub-issues; Linear sub-issues), with a brief in `docs/epics/` from the new `docs/templates/epic.md`. Epics are decided once at G1 (`/decide` applies to their idea sub-issues), never built themselves, and closed when their last sub-issue is released.
- **`/triage group`**: clusters loose issues into proposed epics (title, outcome, members, why) for the product owner to confirm.
- **`/epic <ID>` or `/epic "<theme>"`** (human-invoked): reads an epic's issues and the code, drafts the brief, interviews the product owner (at most five questions per round), then proposes and applies a clean-up: duplicates, gaps, rewrites, splits, order.
- `haam.py issue create --epic`, `--parent N`, `issue link N --parent E`, `issue unlink N`, `issue edit N --title/--body-file`, `issue children E` (with progress, including sub-issues not on the board), `issue list --parent E` / `--no-parent`; `claim` refuses epics; new label `epic` on GitHub and Linear; Epics saved view.

### Changed
- On GitHub Projects, moving an issue to Canceled also closes it as not planned.
- `/next` picks ideas triaged for assessment (Discovery, unassigned) before untriaged ones.
- `/assess` and `/spec` branch from `origin/main` (works in worktrees); the claim message suggests the same.
- Lifecycle, onboarding and adoption docs point to the guide and `/triage`.

### Migration
- `haam.py update`, then re-run the tracker setup to add the `epic` label: GitHub Projects `haam.py github-project --apply`; Linear `haam.py linear --apply` (in your terminal). On GitHub Projects, add the **Triage** (`status:Triage`) and **Epics** (`label:epic`) views to the board.

## [1.2.0] - 2026-10-16

### Added
- **`/work` skill**: the one command to type in a new agent chat window. It gives the chat its own git worktree, copies local files like `.env`, then runs `/next` in just-pick mode and works the item through to the hand-over. `/work bugs`, `/work features` and `/work ideas` restrict it to one stream.
- **`haam.py worktree status|new|prep|list|clean`**: one worktree per agent chat under `.claude/worktrees/` (the same place Claude Code uses). `new` and `prep` copy the git-ignored files listed in `.worktreeinclude`, never tracked files, never overwriting. `clean` removes only worktrees whose PR is merged or closed (or that were never used) and that have nothing unsaved; it shows the plan first.
- `.worktreeinclude` (lists `.env` and `.env.local` to start with).
- `/haam-setup` Phase 8, "Prepare for parallel chats": list the local files, keep test runners out of `.claude/worktrees/`, try a fresh worktree.
- `doctor` has a "Parallel chats" section; the Claude Code session hook says whether the chat is in its own worktree.

### Changed
- `AGENTS.md` §7: one chat, one folder. Agent chats that change files work in their own worktree whenever other chats may be open; the main folder is the human's.
- `/build` branches from `origin/main` (works inside a worktree); `/next` checks the workspace first.
- UAT plans check the branch out detached (`git switch --detach origin/<branch>`), so the human can test while the agent's worktree still has it.
- Onboarding, agent setup, lifecycle and adoption docs explain how to open agent chats in each tool.

### Migration
- `haam.py update` brings everything in. Then, once: check `.worktreeinclude` lists the local files your app needs, and exclude `.claude/worktrees/` from any tool that scans the whole project folder (test runner, linter, file watcher). `/haam-setup` Phase 8 walks you through it.

## [1.1.0] - 2026-10-16

### Added
- **GitHub Projects as a tracker**, alongside Linear. Choose per project with `haam.py config --tracker github|linear`.
  - `haam.py github-project [--apply]`: creates the board, links the repository, sets the 12 HAAM statuses and a Priority field, creates the issue labels, and lists the browser-only steps (saved views).
  - `haam.py issue list|create|view|add|claim|status|priority|label|comment|close`: one command set any agent can use to work the board. `claim` refuses already-claimed or non-Ready issues; human-only moves (Done, Parked, Canceled, Decision→Backlog, `agent-ready`) require `--human`.
  - `tracker-sync.yml` workflow: moves linked issues to In Review when a PR opens and to Deploying when it merges, and puts new issues on the board. Needs the `HAAM_PROJECT_TOKEN` secret; does nothing on Linear projects.
  - GitHub issue forms for ideas and bugs.
  - `invite` shares the board; `dev` and `doctor` check the board and the `project` scope.
- `docs/process/TRACKER.md`: how every tracker operation works on GitHub Projects and on Linear.
- Claim comments can name the machine (`--machine`), for one person working from several computers.

### Changed
- Rules, skills, process docs, templates, the PR template and the reviewer instructions are tracker-neutral. Skills write `<ID>` (`#123` on GitHub Projects, `APP-123` on Linear).
- On GitHub Projects, PRs link issues with `Refs #123` (not `Closes`), so the issue stays open until `/release`.
- The session hook recognises both branch styles (`123-title` and `app-123-title`).

### Migration
- **Existing projects keep Linear**: `"tracker"` defaults to `linear`, so `haam.py update` is all you need.
- **To move to GitHub Projects**: `gh auth refresh -s project`, then `haam.py config --tracker github`, `haam.py github-project --apply`, add the `HAAM_PROJECT_TOKEN` secret, create the board views, and ask your agent to copy open issues across.

## [1.0.0] - 2026-10-16

First public release.

### Added
- Human-Agent Agile Methodology: lifecycle with three work streams (ideas, features, bugs) and five gates (decide, ready, verified, accepted, released), with recorded overrides.
- Shared rules (`AGENTS.md`) and 14 skills in the Agent Skills format: `idea`, `bug`, `assess`, `decide`, `spec`, `next`, `build`, `uat`, `uat-result`, `override`, `release`, `haam-setup`, `haam-onboard`, `haam-update`.
- Support for Claude Code, Cursor, Codex, Grok Build, Gemini CLI and GitHub Copilot.
- Code review layers: commit secret hook (gitleaks), CI secret scan and dependency audit, independent AI spec/quality review and Claude security review, human review for protected areas, human UAT.
- GitHub workflows: `ci`, `security`, `review`, `gates` (UAT label gate), `deploy` (approval-gated).
- Setup tool `haam.py`: `install`, `update`, `config`, `agents`, `github`, `linear`, `invite`, `dev`, `doctor`, `version`, with version tracking in `haam.lock.json`.
- Docs: methodology, gates, adoption guide, per-agent setup, GitHub and Linear setup, developer onboarding, templates (idea, bug, assessment, spec, UAT plan, ADR).

[Unreleased]: https://github.com/jorgedpl/haam-kit/compare/v1.24.0...HEAD
[1.24.0]: https://github.com/jorgedpl/haam-kit/compare/v1.23.0...v1.24.0
[1.23.0]: https://github.com/jorgedpl/haam-kit/compare/v1.22.0...v1.23.0
[1.22.0]: https://github.com/jorgedpl/haam-kit/compare/v1.21.0...v1.22.0
[1.21.0]: https://github.com/jorgedpl/haam-kit/compare/v1.20.0...v1.21.0
[1.20.0]: https://github.com/jorgedpl/haam-kit/compare/v1.19.0...v1.20.0
[1.19.0]: https://github.com/jorgedpl/haam-kit/compare/v1.18.0...v1.19.0
[1.18.0]: https://github.com/jorgedpl/haam-kit/compare/v1.17.0...v1.18.0
[1.17.0]: https://github.com/jorgedpl/haam-kit/compare/v1.16.0...v1.17.0
[1.16.0]: https://github.com/jorgedpl/haam-kit/compare/v1.15.1...v1.16.0
[1.15.1]: https://github.com/jorgedpl/haam-kit/compare/v1.15.0...v1.15.1
[1.15.0]: https://github.com/jorgedpl/haam-kit/compare/v1.14.0...v1.15.0
[1.14.0]: https://github.com/jorgedpl/haam-kit/compare/v1.13.0...v1.14.0
[1.13.0]: https://github.com/jorgedpl/haam-kit/compare/v1.12.0...v1.13.0
[1.12.0]: https://github.com/jorgedpl/haam-kit/compare/v1.11.0...v1.12.0
[1.11.0]: https://github.com/jorgedpl/haam-kit/compare/v1.10.0...v1.11.0
[1.10.0]: https://github.com/jorgedpl/haam-kit/compare/v1.9.1...v1.10.0
[1.9.1]: https://github.com/jorgedpl/haam-kit/compare/v1.9.0...v1.9.1
[1.9.0]: https://github.com/jorgedpl/haam-kit/compare/v1.8.1...v1.9.0
[1.8.1]: https://github.com/jorgedpl/haam-kit/compare/v1.8.0...v1.8.1
[1.8.0]: https://github.com/jorgedpl/haam-kit/compare/v1.7.2...v1.8.0
[1.7.2]: https://github.com/jorgedpl/haam-kit/compare/v1.7.1...v1.7.2
[1.7.1]: https://github.com/jorgedpl/haam-kit/compare/v1.7.0...v1.7.1
[1.7.0]: https://github.com/jorgedpl/haam-kit/compare/v1.6.0...v1.7.0
[1.6.0]: https://github.com/jorgedpl/haam-kit/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/jorgedpl/haam-kit/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/jorgedpl/haam-kit/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/jorgedpl/haam-kit/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/jorgedpl/haam-kit/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/jorgedpl/haam-kit/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/jorgedpl/haam-kit/releases/tag/v1.0.0
