# Gates and overrides

Five gates stand between an idea and production. Each one has a clear owner, a checklist, and where possible an automated enforcement point so the rule doesn't depend on anyone remembering it.

| Gate | Between | Owner | Enforced by |
|---|---|---|---|
| **G1 Decision** | Discovery → Backlog | Human (PO) | Tracker status: only humans run `/decide` |
| **G2 Ready** | Backlog → Ready | Human approves spec | `agent-ready` label; agents only build `agent-ready` issues |
| **G3 Verified** | In Progress → UAT | Automated checks + independent reviewer agent (+ human for protected areas) | Required checks `ci`, `secrets`, `dependencies`, `ai-review`, `security-review` |
| **G4 Accepted** | UAT → merge | Human tester | Required check `release-gate` (needs PR label `uat-passed` or `gate-override`). Only the owner's or a backup approver's labels count. |
| **G5 Released** | merge → production | Human (PO) | GitHub environment `production` with required reviewer |

The table shows the checks-first order. In the default test-first flow, G4 comes before G3: you test the agent's branch first, then the checks run once on what you passed (see the G4 checklist).

---

## G1 Decision checklist

The assessment (or, for an idea built as a prototype, the prototype's notes from `/spike`) must contain:
- [ ] Problem statement and who it's for
- [ ] Value estimate with evidence (or an explicit "no evidence yet")
- [ ] Effort size with reasoning from the codebase
- [ ] Risks: security, data protection (e.g. GDPR), regulatory, operational
- [ ] At least two options plus "do nothing"
- [ ] A recommendation

The human answers one of: **approve** (with priority), **park** (with revisit trigger), **reject** (with reason). For a prototype, they try it first (`/test`), so the decision rests on using it rather than reading about it.

## G2 Definition of Ready

An issue may get `agent-ready` only when:
- [ ] Spec exists in `docs/specs/` and is linked from the issue
- [ ] Acceptance criteria are written as Given / When / Then and each one is testable
- [ ] Scope and **out of scope** are explicit
- [ ] Files/modules likely touched are listed
- [ ] Data, migration and config impact stated (or "none")
- [ ] Unit test plan and UAT outline included
- [ ] Size ≤ 1 day of agent work (~400 changed lines); otherwise split into sub-issues
- [ ] Protected areas touched are flagged (`human-review` label added)
- [ ] Priority set
- [ ] Human approved the spec

## G3 Verified (Definition of Done for code)

- [ ] Every acceptance criterion has at least one automated test
- [ ] `make check` passes locally and in CI (lint, types, unit tests, build)
- [ ] No unrelated changes in the diff
- [ ] Docs touched by the change are updated (`ARCHITECTURE.md`, API docs, env var list)
- [ ] No secrets, no real personal data in code, tests or fixtures
- [ ] PR description follows the template and links the issue (`Refs #123` on GitHub Projects, ID in the title on Linear)
- [ ] `secrets` check green: no keys, tokens or passwords in any commit of the PR
- [ ] `dependencies` check green: no known high/critical vulnerabilities
- [ ] `ai-review` green: independent reviewer agent found no blocking issues
- [ ] `security-review` green: Claude security review found no vulnerabilities
- [ ] Human code review done if the `human-review` label is present

### How code review works

Review is layered so that **no agent ever reviews its own work** and **secrets are caught by deterministic tools, not by judgement**.

| Layer | When | What | Who / what does it |
|---|---|---|---|
| 1. Local secret guard | Before every commit | Blocks commits containing keys/tokens | gitleaks via the git pre-commit hook (everyone, any tool), plus agent-tool hooks where supported (Claude Code; Grok) |
| 2. Self-check | Before opening a PR | `make check` + `/security-review` on own changes | The building agent |
| 3. Deterministic CI | Every PR push | Tests, lint, types, secret scan of every commit, dependency audit | GitHub Actions (`ci`, `secrets`, `dependencies`) |
| 4. Independent AI review | Every PR push (not drafts or docs-only) | Spec conformance, honest tests, correctness, project rules; security vulnerabilities | A separate Claude in GitHub Actions that never saw the code being written (`ai-review`, `security-review`) |
| 5. Human review | PRs labelled `human-review` | Protected areas: core logic, auth, payments, personal data, migrations, infra | Product owner or a designated developer |
| 6. Human acceptance | Every code PR | Behaviour works for real (G4 UAT) | Product owner |

**Rules for the review loop**
- The building agent reads the reviewer's comment, fixes every **Blocking** item and pushes; the reviews re-run automatically.
- If the building agent believes a finding is wrong, it replies on the PR explaining why and asks the human. It never argues in circles: **after two review rounds** that still fail, it stops and hands over to the human.
- Only the owner (or a backup approver) can overrule an AI review, with the PR label `ai-review-overruled`. This is recorded on the PR. It counts only when the login that added it is `product_owner_github` or one of `backup_approvers_github` in `haam.config.json` on the base branch, never a bot.
- AI reviewers can't approve or merge. They can only block.

### If a secret ever reaches GitHub
1. **Revoke and rotate it immediately** with the provider. Assume it is compromised; removing it from the code does not un-leak it.
2. Remove it from the code; use an environment variable documented in `.env.example`.
3. A repo admin rewrites the branch history before merge (a new commit is not enough).
4. Log a `/bug` with priority Urgent to record what happened and what was rotated (never include the secret itself).

**The owner's settings change how G3 runs, not who decides** (`/haam-settings`):
- `ci`: every PR, local (`ci-local`, posted by `haam.py local-ci` on the owner's computer), or off.
- `review`: GitHub, local, protected areas only, or off.
- `nightly`.

The required checks follow the settings (`settings --apply`). The secret scan always runs.

## G4 Accepted (UAT)

In the default test-first flow, G4 comes before G3: the owner tests the agent's pushed branch before a PR exists, and G3 then checks exactly the commit they passed (`haam.py publish`, then `ship`, which refuses anything else).

**No-UAT lane:** G4 is decided up front instead. When the owner marks an issue `uat:skip` (in `/triage`, or "spec approved, no UAT"), the agent opens the PR with the same label and `release-gate` passes once every issue the PR is for carries it (GitHub Projects: the gate reads the issues; Linear: it trusts the PR label). Never when the PR changes a protected area: the gate checks the changed files against `protected_paths` in `haam.config.json` on `main` (agent and CI configuration by default, plus the project's own), adds `human-review` and keeps the lane closed, whatever the labels say. So a kit update never takes the lane: it changes agent configuration, and you review and ship it yourself. G3 still applies in full, and auto-merge (needs `HAAM_PROJECT_TOKEN`) merges only when every required check passes. There's no auto-merge on Linear, nor when CI or either AI review runs anywhere but on GitHub for every PR (auto-merge needs `ci: every-pr` and `review: github`): local results aren't tamper-proof and reduced checks aren't enough on their own, so the owner ships those lane PRs (`ship`), which is still one decision for many. Only a human's decision adds `uat:skip` to an issue (`issue create` and `issue label` refuse it without `--human`).

**Docs lane:** a docs-only PR (only `docs/**` and `*.md`) never needs UAT, and CI and the AI reviews pass it without running. Someone still merges it: the owner, unless they set `docs_merge: auto` (GitHub Projects, with the `HAAM_PROJECT_TOKEN` secret). Then the gate turns on auto-merge for a docs-only PR whose files are all epic briefs, specs or assessments (`docs/epics/`, `docs/specs/`, `docs/assessments/`), and it merges by itself once its checks pass. Whatever agents read as rules stays the owner's to merge: `docs/process/`, `docs/product/`, ADRs in `docs/decisions/`, `AGENTS.md`, the skills and anything in `protected_paths`. Agents never merge, either way. An approved spec changed this way is still caught: the build PR's reviewer compares `docs/specs/` with the approved commit.

**Team mode:** with `mode: team` on `main`, the people in `team_github` hold the gates beside the owner and the backup approvers: their `uat-passed`, `uat:skip`, `gate-override` with its `OVERRIDE:` comment, and `ai-review-overruled` count as the owner's do. So the developer who built a change tests it, passes it and ships it, and nothing on the way to production waits for the owner. The owner keeps one lever on any change: the label `owner-test` on its issue. Then only the owner's (or a backup approver's) pass and override count, and the no-UAT lane is off. A bot never counts, and with no `product_owner_github` nobody does.

**Agents' lane** (the setting `uat: agents-verify`, GitHub Projects): G4 goes by case. Each case of a plan says where it can be shown, in the plan's `Where` column: `test` (a test run, a local run or a test environment), `simulator` (a simulator or emulator), `device` (only a real phone or other device) or `person` (a person's judgement: new design or wording, feel or speed). A fresh chat that didn't build the change runs every `test` and `simulator` case at the handed-over commit and records its verdict with its own marks, never `uat` or `uat-passed`. If that is every case, the ticket is verified (the commit status `agent-verified`, the label `verified-by-agents`, a `🔎 Verified by agents` comment) and needs no test of the owner's. Otherwise it is partly verified (the label `partly-verified`, a `🔎 Partly verified by agents` comment that names the cases): only the `device` and `person` cases come to the owner, in `UAT`, the verified ones aren't asked again, and the ticket ships on the owner's own pass. A change under `owner_test_paths` (the owner's own areas; a renamed file counts by both names) keeps the owner's approval the same way, after the verifier ran every case it could. `haam.py lane <ID>` decides, and these stay the owner's test as a whole: the label `owner-test`, rework after the owner's failed test, commits kept from a prototype, and a plan with no `Where` column or no case an agent can show. The owner is told, can pull any ticket back before `ship` (`test <ID> myself` adds the label `owner-test`, which only they remove), and nothing ships without their `ship`. A push after the verification ends it, unless it changes only `docs/uat/` or `docs/changes/`. The first `agents_verify_shadow` verified tickets (10 by default) still go to the owner's test as well, and every 10th one is verified again on another model (`spot-check`). Setting `uat` back to `owner-decides` makes every ticket not yet shipped the owner's test again. Partly verified tickets count toward the shadow start and the spot-checks too (during the shadow start the owner also tests their verified cases). When the owner fails their part of a partly verified ticket, its rework goes to a verifier again before their part comes back to them. In team mode a person's part goes to the team member whose chat built the ticket, unless the issue has `owner-test`, and the verifier's `needs-owner` verdict adds no `owner-test`.

- [ ] UAT plan exists in `docs/uat/` with numbered steps and expected results
- [ ] Human ran it locally on the branch (test-first: the agent's pushed branch, before any PR; checks-first: the PR branch)
- [ ] All steps pass, or failures are recorded and accepted as follow-up issues
- [ ] The human's pass (`/test` or `/uat-result <ID> pass`) adds the `uat-passed` label to the PR (test-first: `publish` also records it on the tested commit as the `uat` status)
- [ ] The pass covers the code that merges: a push after it removes `uat-passed` (`gates.yml`), unless the new head is the tested commit; `ship` merges only that commit

## G5 Released

- [ ] PR merged to `main` by a human, or by `haam.py ship --human` after the human said `ship`
- [ ] Production deploy approved (environment `production`): in GitHub, or by `ship` on the human's word
- [ ] Post-deploy smoke check passed (`make smoke`, if defined)
- [ ] The issue is marked Done (`ship`, or `/release` for changes merged another way); the release note in `docs/changes/` shipped with it

---

## Overrides

Sometimes production is on fire or a deadline won't wait. Overrides exist for that and are **human-only**.

### Level 1: skip UAT (most common)
Use when the fix is urgent and verified by tests but there's no time for a full UAT cycle.

1. Human runs `/override <ID> "<reason>"` (for a PR with no issue: `/override PR <number> "<reason>"`), or manually comments `OVERRIDE: <reason>` on the PR (the comment must start with `OVERRIDE:`) and adds the PR label `gate-override`. Both count only from the owner's or a backup approver's login (`product_owner_github`, `backup_approvers_github` in `haam.config.json` on main), never a bot; the same holds for `uat-passed` and for the issue's `uat:skip`. While agents sign in to GitHub as the owner, GitHub cannot tell the owner from an agent, so this stops bots and every other account, not an agent that ignores the rules. The release gate runs from main's copy of `gates.yml` (`pull_request_target`), so a PR cannot rewrite the gate that judges it.
2. The `release-gate` check passes on the override label.
3. CI (`ci` check) **still must pass**.
4. When the PR has an issue, the agent creates a follow-up issue in the tracker: `Post-override UAT for <ID>` (priority High, label `stream:bug`, `override-followup`), so the skipped verification still happens after the fact.

### Level 2: emergency bypass (rare)
Use only when CI itself is broken or blocking a production fix.

1. A repository admin merges with "bypass branch protections" in GitHub.
2. The admin comments `EMERGENCY BYPASS: <reason>` on the PR.
3. Follow-up issue created as above, plus a second one to fix whatever blocked CI.

### Override rules
- Agents **never** add `gate-override`, never bypass protections, and never suggest overriding unless the human raises it first.
- Every override must have a written reason on the PR.
- Overrides are reviewed at the weekly backlog review: filter the tracker by label `override-followup`.
