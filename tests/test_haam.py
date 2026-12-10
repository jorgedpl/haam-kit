"""Tests for the HAAM setup tool (template/tools/haam/haam.py).

Run:  python3 -m unittest discover -s tests -v
Uses only the standard library. GitHub and Linear are replaced by local stand-ins (tests/fakes.py).
"""

import json
import sys as _sys
_sys.dont_write_bytecode = True  # keep the kit free of __pycache__
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from fakes import GOOD_KEY, FakeLinear, install_fake_gh, install_fake_gh_projects  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "template"
TOOL = KIT / "tools" / "haam" / "haam.py"


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def git_out(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class ToolTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="haam-test-"))
        self.proj = self.tmp / "project"
        self.proj.mkdir()
        git(self.proj, "init", "-q", "-b", "main")
        git(self.proj, "config", "user.email", "test@example.com")
        git(self.proj, "config", "user.name", "Test")
        git(self.proj, "remote", "add", "origin", "git@github.com:example-org/example-app.git")
        (self.proj / "README.md").write_text("# Example\n")
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "init")
        self.env = {**os.environ, "NO_COLOR": "1"}
        self.env.pop("LINEAR_API_KEY", None)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_tool(self, *args, tool=TOOL, cwd=None, env=None, check=True):
        p = subprocess.run([sys.executable, str(tool), *args], cwd=cwd or self.proj, env=env or self.env,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if check and p.returncode != 0:
            self.fail(f"haam {' '.join(args)} failed ({p.returncode}):\n{p.stdout}\n{p.stderr}")
        return p

    def run_json(self, *args, **kw):
        return json.loads(self.run_tool(*args, "--json", **kw).stdout)

    def installed_tool(self):
        return self.proj / "tools" / "haam" / "haam.py"

    def install(self):
        return self.run_tool("install", "--target", str(self.proj))

    def lock(self):
        return json.loads((self.proj / "haam.lock.json").read_text())


GATE_HARNESS = r"""
const scenario = JSON.parse(process.argv[process.argv.length - 1]);
const calls = { statuses: [], outputs: {}, warnings: [], labels: [] };
const pr = Object.assign({ number: 7, title: '#12: Bump deps', head: { ref: '12-bump', sha: 'abc' }, base: { ref: 'main' },
  draft: false, auto_merge: null, node_id: 'PR_1', labels: [] }, scenario.pr);
const issue = (n) => scenario.issues[n] === undefined ? null : Object.assign({ state: 'open', labels: [] },
  Array.isArray(scenario.issues[n]) ? { labels: scenario.issues[n] } : scenario.issues[n]);
const github = {
  // Every label was added by the owner unless the scenario names another login (the gate counts only the owner's).
  paginate: async (fn, params) => fn === 'files' ? scenario.files : fn === 'pulls' ? [pr] : fn === 'commits' ? (scenario.commits || [])
    : fn === 'events' ? (params.issue_number === pr.number ? pr.labels.map(l => l.name) : (issue(params.issue_number) || { labels: [] }).labels)
        .map(name => ({ event: 'labeled', label: { name }, actor: { login: scenario.labeller || 'octo-owner', type: 'User' } }))
    : fn === 'comments' ? (scenario.comments || []) : [],
  rest: {
    pulls: { get: async () => ({ data: pr }), listFiles: 'files', list: 'pulls', listCommits: 'commits' },
    issues: { get: async ({ issue_number }) => {
                const i = issue(issue_number);
                if (!i) throw new Error('Not Found');
                return { data: Object.assign({}, i, { labels: i.labels.map(n => ({ name: n })) }) };
              },
              listComments: 'comments', listEvents: 'events', removeLabel: async () => {}, createComment: async () => {},
              addLabels: async (x) => calls.labels.push(...x.labels) },
    repos: { getContent: async () => ({ data: { content: Buffer.from(JSON.stringify(Object.assign({ tracker: scenario.tracker,
                 product_owner_github: scenario.owner === undefined ? 'octo-owner' : scenario.owner },
                 scenario.protected ? { protected_paths: scenario.protected } : {},
                 scenario.uat ? { uat: scenario.uat } : {},
                 scenario.docs_merge ? { docs_merge: scenario.docs_merge } : {}))).toString('base64') } }),
             createCommitStatus: async (x) => calls.statuses.push(x), listCommitStatusesForRef: 'statuses' },
  },
};
const context = { repo: { owner: 'o', repo: 'r' }, eventName: scenario.event || 'pull_request_target',
  payload: scenario.event === 'issues' ? { action: 'unlabeled', issue: { number: 12 } }
                                       : { action: 'labeled', pull_request: { number: 7 } } };
process.env.REVIEW_MODE = scenario.review || '';
process.env.CI_MODE = scenario.ci || '';
const core = { info: () => {}, notice: () => {}, warning: (m) => calls.warnings.push(m),
               setOutput: (k, v) => { calls.outputs[k] = v; } };
(async () => {
  await (async function () { BODY })();
  console.log(JSON.stringify(calls));
})();
"""


class TestRepository(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_gate_no_uat_lane(self):
        """Run gates.yml's script against fake GitHub data: the lane needs the owner's uat:skip on every issue."""
        gates = (KIT / ".github/workflows/gates.yml").read_text()
        script = re.search(r"script: \|\n(.*?)\n\s*- name: ", gates, re.S).group(1)
        body = "\n".join(l[12:] for l in script.splitlines())
        code = GATE_HARNESS.replace("BODY", body)

        def gate(**sc):
            sc.setdefault("files", [{"filename": "src/app.py"}])
            sc.setdefault("tracker", "github")
            sc.setdefault("issues", {})
            sc.setdefault("pr", {})
            sc["pr"]["labels"] = [{"name": n} for n in sc["pr"].get("labels", [])]
            p = subprocess.run(["node", "-e", code, json.dumps(sc)], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            calls = json.loads(p.stdout)
            return calls["statuses"][-1]["state"], calls["statuses"][-1]["description"], calls

        st, desc, calls = gate(pr={"labels": ["uat:skip"]}, issues={12: ["uat:skip"]})
        self.assertEqual(st, "success")
        self.assertEqual(calls["outputs"], {"enable": "7", "disable": ""})           # auto-merge turned on
        st, desc, _ = gate(pr={"labels": ["uat:skip"]}, issues={12: []})          # the owner didn't mark the issue
        self.assertEqual(st, "failure")
        self.assertIn("marked uat:skip", desc)
        st, desc, _ = gate(pr={"title": "#12 #13: Batch", "labels": ["uat:skip"]}, issues={12: ["uat:skip"], 13: []})
        self.assertEqual(st, "failure")                                             # every issue in a batch
        st, desc, _ = gate(pr={"title": "#7: x", "head": {"ref": "x", "sha": "a"}, "labels": ["uat:skip"]},
                           issues={7: {"labels": ["uat:skip"], "pull_request": {}}})
        self.assertEqual(st, "failure")                                             # its own label isn't the owner's
        st, desc, _ = gate(pr={"labels": ["uat:skip"]}, issues={12: {"labels": ["uat:skip"], "state": "closed"}})
        self.assertEqual(st, "failure")                                             # a closed issue doesn't count
        st, desc, calls = gate(pr={"labels": ["uat:skip", "human-review"], "auto_merge": {"x": 1}},
                               issues={12: ["uat:skip"]})
        self.assertEqual(st, "failure")                                             # never for protected areas
        self.assertEqual(calls["outputs"]["disable"], "7")                          # ...and auto-merge goes off
        st, desc, calls = gate(pr={"labels": ["uat:skip"]}, tracker="linear")
        self.assertEqual(st, "success")
        self.assertEqual(calls["outputs"]["enable"], "")                            # Linear: the owner ships it
        st, desc, _ = gate(pr={"labels": []}, issues={12: ["uat:skip"]})
        self.assertEqual(st, "failure")                                             # the PR must carry it too
        st, desc, calls = gate(pr={"labels": ["uat:skip"], "draft": True}, issues={12: ["uat:skip"]})
        self.assertEqual(calls["outputs"]["enable"], "")                            # drafts never auto-merge
        st, desc, calls = gate(pr={"labels": ["uat:skip"]}, issues={12: ["uat:skip"]}, review="local")
        self.assertEqual(st, "success")
        self.assertEqual(calls["outputs"]["enable"], "")                            # local reviews: the owner ships
        # Protected areas come from the changed files, whatever the labels say
        st, desc, calls = gate(pr={"labels": ["uat:skip"]}, issues={12: ["uat:skip"]},
                               files=[{"filename": "src/app.py"}, {"filename": ".github/workflows/deploy.yml"}])
        self.assertEqual(st, "failure")
        self.assertIn("protected areas", desc)
        self.assertEqual(calls["labels"], ["human-review"])                         # labelled for a human review
        st, desc, calls = gate(pr={"labels": ["uat:skip"]}, issues={12: ["uat:skip"]}, protected=["src/auth/**"],
                               files=[{"filename": "src/auth/login.py"}])
        self.assertEqual(st, "failure")                                             # the project's own areas too
        st, desc, calls = gate(pr={"labels": ["uat:skip"]}, issues={12: ["uat:skip"]}, protected=["src/auth/**"],
                               files=[{"filename": "src/login.py", "previous_filename": "src/auth/login.py"}])
        self.assertEqual(st, "failure")                                             # moved out of a protected folder
        st, desc, calls = gate(pr={"labels": ["uat:skip"]}, issues={12: ["uat:skip"]}, protected=["src/auth/**"],
                               files=[{"filename": "src/billing.py"}])
        self.assertEqual(st, "success")
        self.assertEqual(calls["labels"], [])
        # A spike never merges, whatever its labels, even docs-only
        for labels, files in ((["uat-passed"], [{"filename": "src/app.py"}]), (["gate-override"], [{"filename": "src/a.py"}]),
                              ([], [{"filename": "docs/notes.md"}])):
            st, desc, calls = gate(pr={"title": "#12: Prototype", "head": {"ref": "spike/12-try", "sha": "s"},
                                       "labels": labels}, issues={12: ["uat:skip"]}, files=files)
            self.assertEqual(st, "failure", labels)
            self.assertIn("Spike branch", desc)
        st, desc, _ = gate(pr={"title": "#12: P", "head": {"ref": "SPIKE/12-try", "sha": "s"}, "labels": ["uat-passed"]})
        self.assertEqual(st, "failure")                                             # any case
        st, desc, _ = gate(pr={"labels": ["uat-passed"]}, files=[{"filename": "prototypes/voice/app.py"}])
        self.assertEqual(st, "failure")                                             # prototypes/ never merges
        self.assertIn("prototypes/", desc)
        st, desc, calls = gate(pr={"labels": ["uat:skip"]}, issues={12: ["uat:skip"]},
                               commits=[{"commit": {"message": "#12: spike: try voice notes"}}])
        self.assertEqual(st, "failure")                                             # kept prototype code: no lane
        self.assertIn("prototype", desc)
        self.assertEqual(calls["outputs"]["enable"], "")
        # The uat setting: always (no lane at all) and bugs-skip (a bug counts as marked)
        st, desc, calls = gate(pr={"labels": ["uat:skip"]}, issues={12: ["uat:skip"]}, uat="always")
        self.assertEqual(st, "failure")
        self.assertIn("every change", desc)
        st, desc, calls = gate(pr={"labels": ["uat:skip"]}, issues={12: ["stream:bug"]}, uat="bugs-skip")
        self.assertEqual(st, "failure")                 # a stream label isn't the owner's mark (anyone sets it)
        st, desc, calls = gate(pr={"labels": ["uat:skip"]}, issues={12: ["stream:bug", "uat:skip"]}, uat="bugs-skip")
        self.assertEqual(st, "success")
        # Auto-merge only when CI and both AI reviews really run on GitHub
        for review, ci in (("protected-only", ""), ("off", ""), ("", "off"), ("", "local")):
            st, desc, calls = gate(pr={"labels": ["uat:skip"]}, issues={12: ["uat:skip"]}, review=review, ci=ci)
            self.assertEqual((st, calls["outputs"]["enable"]), ("success", ""), (review, ci))
        # The owner takes uat:skip off the issue: its open PR is re-checked and loses auto-merge
        st, desc, calls = gate(event="issues", pr={"labels": ["uat:skip"], "auto_merge": {"x": 1}}, issues={12: []})
        self.assertEqual(st, "failure")
        self.assertEqual(calls["outputs"]["disable"], "7")

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_gate_docs_lane(self):
        """docs_merge: auto merges a docs-only PR of briefs, specs and assessments; anything that steers agents stays the owner's."""
        gates = (KIT / ".github/workflows/gates.yml").read_text()
        script = re.search(r"script: \|\n(.*?)\n\s*- name: ", gates, re.S).group(1)
        code = GATE_HARNESS.replace("BODY", "\n".join(l[12:] for l in script.splitlines()))

        def gate(**sc):
            sc.setdefault("tracker", "github")
            sc.setdefault("issues", {})
            sc.setdefault("pr", {})
            sc["pr"]["labels"] = [{"name": n} for n in sc["pr"].get("labels", [])]
            p = subprocess.run(["node", "-e", code, json.dumps(sc)], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            calls = json.loads(p.stdout)
            return calls["statuses"][-1]["state"], calls["statuses"][-1]["description"], calls["outputs"]

        brief = [{"filename": "docs/epics/GH-12-onboarding.md"}]
        lane_files = brief + [{"filename": "docs/specs/GH-13-a.md"}, {"filename": "docs/assessments/GH-14-b.md"}]
        # Off by default (docs_merge: owner): the gate passes, nothing merges by itself
        st, desc, out = gate(files=lane_files)
        self.assertEqual((st, desc, out["enable"]), ("success", "Docs-only change: UAT not required", ""))
        # On: briefs, specs and assessments merge by themselves, with no issue, label or test needed
        st, desc, out = gate(files=lane_files, docs_merge="auto")
        self.assertEqual((st, out["enable"]), ("success", "7"))
        self.assertIn("merges by itself", desc)
        # Whatever agents read as rules stays the owner's: still green, but no auto-merge, and the gate says why
        for f in ("docs/process/LIFECYCLE.md", "docs/product/PRODUCT.md", "docs/decisions/0002-use-x.md",
                  "docs/templates/feature-spec.md", "AGENTS.md", ".agents/skills/build/SKILL.md", "README.md",
                  "docs/specsheet.md"):
            st, desc, out = gate(files=brief + [{"filename": f}], docs_merge="auto")
            self.assertEqual((st, out["enable"]), ("success", ""), f)
            self.assertIn("the owner merges it", desc, f)
        # Moved in from outside the lane: the old path counts too
        st, desc, out = gate(files=[{"filename": "docs/specs/x.md", "previous_filename": "docs/process/GATES.md"}],
                             docs_merge="auto")
        self.assertEqual(out["enable"], "")
        # The owner's own protected paths, the human-review label, drafts, spikes and Linear: no auto-merge
        st, desc, out = gate(files=brief, docs_merge="auto", protected=["docs/epics/**"])
        self.assertEqual(out["enable"], "")
        self.assertIn("protected areas", desc)
        for sc in ({"pr": {"labels": ["human-review"]}}, {"pr": {"draft": True}}, {"tracker": "linear"},
                   {"pr": {"head": {"ref": "spike/12-try", "sha": "s"}}}):
            st, desc, out = gate(files=brief, docs_merge="auto", **sc)
            self.assertEqual(out.get("enable", ""), "", sc)
        # Not tied to the CI and review settings: docs-only PRs skip both anyway
        st, desc, out = gate(files=brief, docs_merge="auto", review="local", ci="off")
        self.assertEqual(out["enable"], "7")
        # A push that adds a file outside the lane turns auto-merge off again
        st, desc, out = gate(files=brief + [{"filename": "src/app.py"}], docs_merge="auto", pr={"auto_merge": {"x": 1}})
        self.assertEqual((st, out["disable"]), ("failure", "7"))

    def test_protected_path_patterns(self):
        """haam.py's patterns match exactly what the gate's do (the gate decides; the tool tells agents early)."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("haam_mod", TOOL)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        pats = mod.DEFAULT_CONFIG["protected_paths"] + ["src/**/auth/*.py", "db/migrations/**", "./payments/",
                                                         "billing", "/infra/"]
        files = [".github/workflows/ci.yml", "AGENTS.md", "docs/AGENTS.md", "src/app/auth/login.py", "src/auth/login.py",
                 "src/app/auth/deep/x.py", "db/migrations/0001.sql", "Makefile", "src/Makefile", "tools/haam/haam.py",
                 ".gitleaks.toml", "README.md", "payments/charge.py", "billing/invoice.py", "billing.md", "infra/a/b.tf"]
        py = mod.protected_matches(pats, files)
        self.assertEqual(py, [".github/workflows/ci.yml", "AGENTS.md", "src/app/auth/login.py", "src/auth/login.py",
                              "db/migrations/0001.sql", "Makefile", "tools/haam/haam.py", ".gitleaks.toml",
                              "payments/charge.py", "billing/invoice.py", "infra/a/b.tf"])
        gates = (KIT / ".github/workflows/gates.yml").read_text()
        js_defaults = re.search(r"let protectedPaths = (\[.*?\]);", gates, re.S).group(1)
        self.assertEqual(json.loads(js_defaults.replace("'", '"')), mod.DEFAULT_CONFIG["protected_paths"])
        if shutil.which("node"):
            fn = re.search(r"(const globRe = .*?\n\s*\};)", gates, re.S).group(1)
            js = fn + "\nconst pats = " + json.dumps(pats) + ", files = " + json.dumps(files) + ";\n" \
                "console.log(JSON.stringify(files.filter(f => pats.map(globRe).some(r => r.test(f)))));"
            p = subprocess.run(["node", "-e", js], capture_output=True, text=True)
            self.assertEqual(json.loads(p.stdout), py, p.stderr)

    def test_override_comment_satisfies_the_gate(self):
        """The comment /override posts must be one gates.yml accepts, and one that starts a gate run."""
        gates = (KIT / ".github/workflows/gates.yml").read_text()
        js = re.search(r"comments\.filter\(c =>\s*/(.+?)/\.test\(c\.body\)\)", gates).group(1)
        accepts = re.compile(js.replace("\\/", "/"))
        triggers = re.findall(r"startsWith\(github\.event\.comment\.body, '([^']+)'\)", gates)
        skill = (KIT / ".agents/skills/override/SKILL.md").read_text()
        body = re.search(r'gh pr comment <pr> --body "([^"]+)"', skill).group(1)
        posted = body.replace("<reason>", "Hotfix for login outage").replace("<user>", "octocat")
        self.assertTrue(accepts.search(posted), posted)
        self.assertTrue(any(posted.lower().startswith(t.lower()) for t in triggers), (triggers, posted))
        self.assertTrue(accepts.search("OVERRIDE (Level 1, skip UAT) by octocat: old wording"))
        self.assertFalse(accepts.search("Override is not justified here: wait for UAT"))
        self.assertFalse(accepts.search("Override the default timeout: see config.py"))
        self.assertTrue(accepts.search("OVERRIDE: urgent fix"))
        self.assertTrue(accepts.search("EMERGENCY BYPASS: CI broken"))
        self.assertFalse(accepts.search("Please don't OVERRIDE: this"))     # must start the comment
        self.assertFalse(accepts.search("OVERRIDE:"))                       # needs a reason

    def test_versions_match(self):
        tool_version = re.search(r'^VERSION = "([^"]+)"', TOOL.read_text(), re.M).group(1)
        self.assertEqual((ROOT / "VERSION").read_text().strip(), tool_version)
        self.assertIn(f"## [{tool_version}]", (ROOT / "CHANGELOG.md").read_text())

    def test_template_has_no_project_or_build_leftovers(self):
        for bad in ("haam.config.json", "haam.lock.json", ".haam", "__pycache__", ".env"):
            self.assertFalse(list(KIT.rglob(bad)), f"{bad} must not be in the template")

    def test_every_skill_is_valid_and_human_only_skills_are_marked(self):
        skills = sorted(KIT.glob(".agents/skills/*/SKILL.md"))
        self.assertGreaterEqual(len(skills), 14)
        human_only = {"triage", "decide", "uat-result", "override", "release", "haam-setup", "haam-onboard", "haam-update",
                      "haam-settings", "test", "epic"}
        for s in skills:
            front = s.read_text().split("---")[1]
            name = re.search(r"^name: (.+)$", front, re.M).group(1).strip()
            self.assertEqual(name, s.parent.name)
            self.assertRegex(front, r"(?m)^description: .{20,}")
            if name in human_only:
                self.assertIn("disable-model-invocation: true", front, name)
                self.assertTrue((s.parent / "agents" / "openai.yaml").exists(), f"{name}: Codex policy missing")

    def test_json_configs_parse(self):
        for rel in (".mcp.json", ".cursor/mcp.json", ".gemini/settings.json", ".claude/settings.json"):
            json.loads((KIT / rel).read_text())

    def test_skill_links_point_to_shared_folder(self):
        for rel in (".claude/skills", ".grok/skills"):
            p = KIT / rel
            self.assertTrue(p.is_symlink(), rel)
            self.assertEqual(p.resolve(), (KIT / ".agents/skills").resolve())


class TestInstall(ToolTestCase):
    def test_fresh_install(self):
        out = self.install().stdout
        self.assertIn("files added", out)
        self.assertTrue((self.proj / "AGENTS.md").exists())
        self.assertTrue((self.proj / ".agents/skills/build/SKILL.md").exists())
        self.assertFalse((self.proj / "START-HERE.md").exists())
        self.assertFalse((self.proj / ".gitignore.additions").exists())
        gi = (self.proj / ".gitignore").read_text()
        self.assertIn("# --- HAAM ---", gi)
        self.assertIn("# --- /HAAM ---", gi)
        lock = self.lock()
        self.assertEqual(lock["kit_version"], re.search(r'VERSION = "([^"]+)"', TOOL.read_text()).group(1))
        self.assertIn("AGENTS.md", lock["files"])
        self.assertTrue(os.access(self.installed_tool(), os.X_OK))

    def test_dry_run_writes_nothing(self):
        before = sorted(p.name for p in self.proj.iterdir())
        self.run_tool("install", "--target", str(self.proj), "--dry-run")
        self.assertEqual(before, sorted(p.name for p in self.proj.iterdir()))

    def test_never_overwrites_and_merges_settings(self):
        (self.proj / "CLAUDE.md").write_text("# Old rules\nUse pnpm.\n")
        (self.proj / ".mcp.json").write_text(json.dumps({"mcpServers": {"sentry": {"type": "http", "url": "https://example.com/mcp"}}}))
        (self.proj / ".claude").mkdir()
        (self.proj / ".claude/settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(pnpm test:*)"]}}))
        out = self.install().stdout
        self.assertEqual((self.proj / "CLAUDE.md").read_text(), "# Old rules\nUse pnpm.\n")
        self.assertTrue((self.proj / ".haam/incoming/CLAUDE.md").exists())
        self.assertIn("Kept your existing CLAUDE.md", out)
        mcp = json.loads((self.proj / ".mcp.json").read_text())["mcpServers"]
        self.assertEqual(set(mcp), {"sentry", "linear"})
        settings = json.loads((self.proj / ".claude/settings.json").read_text())
        self.assertIn("Bash(pnpm test:*)", settings["permissions"]["allow"])
        self.assertIn("Bash(gh pr merge:*)", settings["permissions"]["deny"])
        self.assertIn("PreToolUse", settings["hooks"])

    def test_kit_files_hidden_by_project_gitignore_are_reincluded(self):
        (self.proj / ".gitignore").write_text("**/build/\n")
        (self.proj / "scripts").mkdir()
        (self.proj / "scripts/lab-x.sh").write_text("echo lab\n")
        self.install()
        gi = (self.proj / ".gitignore").read_text()
        self.assertIn("!/.agents/skills/build/", gi)
        p = subprocess.run(["git", "check-ignore", "-q", ".agents/skills/build/SKILL.md"], cwd=self.proj)
        self.assertEqual(p.returncode, 1)                       # no longer ignored
        self.assertFalse(os.access(self.proj / "scripts/lab-x.sh", os.X_OK))   # the project's own file untouched
        self.assertTrue(os.access(self.proj / "scripts/scan-secrets.sh", os.X_OK))
        # A second install keeps the negation, even when the project adds rules after the HAAM block
        with open(self.proj / ".gitignore", "a") as f:
            f.write("\n**/build/\n")
        self.install()
        gi = (self.proj / ".gitignore").read_text()
        self.assertTrue(gi.rstrip().endswith("# <<< HAAM re-include"))
        self.assertEqual(gi.count("!/.agents/skills/build/"), 1)
        p = subprocess.run(["git", "check-ignore", "-q", ".agents/skills/build/SKILL.md"], cwd=self.proj)
        self.assertEqual(p.returncode, 1)

    def test_reinstall_is_idempotent(self):
        self.install()
        self.run_tool("config", "--product", "Acme", "--team-key", "ACM", "--github-repo", "example-org/example-app",
                      "--owner", "octocat", tool=self.installed_tool())
        out = self.install().stdout
        self.assertIn("0 files added", out)
        self.assertNotIn("Kept your existing", out)
        self.assertNotIn("merged automatically", out)


class TestConfig(ToolTestCase):
    def test_config_applies_key_and_product_everywhere(self):
        self.install()
        self.run_tool("config", "--product", "Acme", "--team-key", "ACM", "--github-repo", "example-org/example-app",
                      "--owner", "octocat", tool=self.installed_tool())
        agents = (self.proj / "AGENTS.md").read_text()
        self.assertIn("You are working on **Acme**", agents)
        self.assertIn("`ACM-123", agents)
        self.assertIn("acm-123-short-title", agents)
        self.assertNotRegex(agents, r"\bAPP\b")
        self.assertNotIn("replace with your team key", agents)
        cfg = json.loads((self.proj / "haam.config.json").read_text())
        self.assertEqual(cfg["_applied"]["team_key"], "ACM")

    def test_rejects_bad_team_key(self):
        self.install()
        p = self.run_tool("config", "--team-key", "a b", tool=self.installed_tool(), check=False)
        self.assertNotEqual(p.returncode, 0)

    def test_detects_repo_from_remote(self):
        self.install()
        self.run_tool("config", "--product", "Acme", tool=self.installed_tool())
        cfg = json.loads((self.proj / "haam.config.json").read_text())
        self.assertEqual(cfg["github_repo"], "example-org/example-app")


class TestUpdate(ToolTestCase):
    def make_new_kit(self, version="9.9.9"):
        """A copy of the kit at a newer version, with typical changes."""
        new = self.tmp / "new-kit" / "template"
        shutil.copytree(KIT, new, symlinks=True)
        tool = new / "tools/haam/haam.py"
        tool.write_text(re.sub(r'^VERSION = "[^"]+"', f'VERSION = "{version}"', tool.read_text(), flags=re.M))
        return new

    def test_three_way_update(self):
        self.install()
        self.run_tool("config", "--product", "Acme", "--team-key", "ACM", "--github-repo", "example-org/example-app",
                      "--owner", "octocat", tool=self.installed_tool())
        new = self.make_new_kit()
        # Kit changed a file the project never touched
        (new / "docs/process/GATES.md").write_text((new / "docs/process/GATES.md").read_text() + "\nNew kit text.\n")
        # Project customised a file the kit didn't change
        prod = self.proj / "docs/product/PRODUCT.md"
        prod.write_text("# Product context\nAcme specifics.\n")
        # Both changed
        (self.proj / "AGENTS.md").write_text((self.proj / "AGENTS.md").read_text() + "\n## Project specifics\nUse pnpm.\n")
        (new / "AGENTS.md").write_text((new / "AGENTS.md").read_text() + "\n## 12. New kit section\n")
        # New file in the kit; file removed from the kit
        (new / "docs/setup/NEW-GUIDE.md").write_text("# New guide for APP\n")
        (new / "docs/templates/adr.md").unlink()

        new_tool = new / "tools/haam/haam.py"
        plan = self.run_tool("update", "--target", str(self.proj), tool=new_tool).stdout
        self.assertIn("Plan only", plan)
        self.assertNotIn("New kit text", (self.proj / "docs/process/GATES.md").read_text())

        self.run_tool("update", "--target", str(self.proj), "--apply", tool=new_tool)
        self.assertIn("New kit text", (self.proj / "docs/process/GATES.md").read_text())          # updated
        self.assertEqual(prod.read_text(), "# Product context\nAcme specifics.\n")                  # kept
        self.assertIn("Use pnpm", (self.proj / "AGENTS.md").read_text())                            # not overwritten
        self.assertIn("New kit section", (self.proj / ".haam/incoming/AGENTS.md").read_text())      # set aside to merge
        self.assertIn("ACM", (self.proj / ".haam/incoming/AGENTS.md").read_text())                  # rendered for project
        self.assertEqual((self.proj / "docs/setup/NEW-GUIDE.md").read_text(), "# New guide for ACM\n")  # added, renamed
        self.assertTrue((self.proj / "docs/templates/adr.md").exists())                              # never deleted
        lock = self.lock()
        self.assertEqual(lock["kit_version"], "9.9.9")
        self.assertNotIn("docs/templates/adr.md", lock["files"])

        # Running the same update again changes nothing
        again = self.run_json("update", "--target", str(self.proj), tool=new_tool)
        texts = [i["text"] for s in again["sections"] for i in s["items"]]
        self.assertIn("0 new files", texts)
        self.assertIn("0 files updated (you hadn't changed them)", texts)
        self.assertFalse([t for t in texts if t.startswith("Needs a merge")])

    def test_project_patch_survives_update(self):
        self.install()
        self.run_tool("config", "--product", "Acme", "--team-key", "ACM", "--github-repo", "example-org/example-app",
                      "--owner", "octocat", tool=self.installed_tool())
        skill = self.proj / ".agents/skills/idea/SKILL.md"
        skill.write_text(skill.read_text() + "\n<!-- HAAM:project-patch:acme -->\nAcme: always set Area.\n"
                         "<!-- /HAAM:project-patch:acme -->\n")
        new = self.make_new_kit()
        (new / ".agents/skills/idea/SKILL.md").write_text(
            (new / ".agents/skills/idea/SKILL.md").read_text() + "\n## Kit tip\nNew kit advice.\n")
        new_tool = new / "tools/haam/haam.py"
        plan = self.run_json("update", "--target", str(self.proj), tool=new_tool)
        texts = [i["text"] for s in plan["sections"] for i in s["items"]]
        self.assertTrue(any("project-patch" in t for t in texts), texts)
        self.assertFalse([t for t in texts if t.startswith("Needs a merge")])
        self.run_tool("update", "--target", str(self.proj), "--apply", tool=new_tool)
        body = skill.read_text()
        self.assertIn("Kit tip", body)
        self.assertIn("Acme: always set Area.", body)
        self.assertIn("HAAM:project-patch:acme", body)
        self.assertFalse((self.proj / ".haam/incoming/.agents/skills/idea/SKILL.md").exists())

    def test_github_tracker_never_gets_the_linear_connection(self):
        self.install()
        settings = self.proj / ".claude/settings.json"
        self.assertIn("linear", json.loads(settings.read_text()).get("enabledMcpjsonServers", []))
        self.run_tool("config", "--product", "Acme", "--tracker", "github", "--team-key", "ACM",
                      "--github-repo", "example-org/example-app", "--owner", "octocat", tool=self.installed_tool())
        self.assertNotIn("linear", json.loads(settings.read_text()).get("enabledMcpjsonServers", []))
        self.assertFalse((self.proj / ".mcp.json").exists())          # it held only the Linear connection
        self.assertFalse((self.proj / ".cursor/mcp.json").exists())
        # The project's own MCP server is kept, and updates never bring Linear back
        (self.proj / ".mcp.json").write_text(json.dumps({"mcpServers": {"db": {"command": "db-mcp"}}}))
        new = self.make_new_kit()
        new_tool = new / "tools/haam/haam.py"
        self.run_tool("update", "--target", str(self.proj), "--apply", tool=new_tool)
        self.run_tool("update", "--target", str(self.proj), "--apply", tool=new_tool)
        self.assertNotIn("linear", json.loads(settings.read_text()).get("enabledMcpjsonServers", []))
        self.assertEqual(json.loads((self.proj / ".mcp.json").read_text()), {"mcpServers": {"db": {"command": "db-mcp"}}})
        self.assertFalse((self.proj / ".cursor/mcp.json").exists())
        self.assertIn("hooks", json.loads(settings.read_text()))      # the rest of the settings still merge
        out = self.run_tool("agents", tool=new_tool).stdout
        self.assertNotIn("declares Linear", out)
        # Updates that change nothing say so
        again = self.run_json("update", "--target", str(self.proj), "--apply", tool=new_tool)
        texts = [i["text"] for sec in again["sections"] for i in sec["items"]]
        self.assertFalse([t for t in texts if "merged" in t or "Linear connection taken out" in t], texts)
        # A project's own server called "linear" stays on
        (self.proj / ".mcp.json").write_text(json.dumps({"mcpServers": {"linear": {"command": "my-linear-proxy"}}}))
        st = json.loads(settings.read_text())
        st["enabledMcpjsonServers"] = ["linear"]
        settings.write_text(json.dumps(st))
        self.run_tool("agents", "--apply", tool=new_tool)
        self.assertEqual(json.loads(settings.read_text())["enabledMcpjsonServers"], ["linear"])
        self.assertIn("linear", json.loads((self.proj / ".mcp.json").read_text())["mcpServers"])

    def test_removed_mcp_json_is_not_switched_back_on(self):
        self.install()
        self.run_tool("config", "--product", "Acme", "--tracker", "linear", "--team-key", "ACM",
                      "--github-repo", "example-org/example-app", "--owner", "octocat", tool=self.installed_tool())
        (self.proj / ".mcp.json").unlink()
        settings = self.proj / ".claude/settings.json"
        st = json.loads(settings.read_text())
        st["enabledMcpjsonServers"] = []
        settings.write_text(json.dumps(st))
        new_tool = self.make_new_kit() / "tools/haam/haam.py"
        self.run_tool("update", "--target", str(self.proj), "--apply", tool=new_tool)
        self.assertFalse((self.proj / ".mcp.json").exists())
        self.assertEqual(json.loads(settings.read_text())["enabledMcpjsonServers"], [])

    def test_switching_back_to_linear_restores_the_connection(self):
        self.install()
        tool = self.installed_tool()
        args = ["--product", "Acme", "--team-key", "ACM", "--github-repo", "example-org/example-app", "--owner", "octocat"]
        self.run_tool("config", "--tracker", "github", *args, tool=tool)
        self.assertFalse((self.proj / ".mcp.json").exists())
        self.run_tool("config", "--tracker", "linear", *args, tool=tool)
        new_tool = self.make_new_kit() / "tools/haam/haam.py"
        self.run_tool("update", "--target", str(self.proj), "--apply", tool=new_tool)
        self.assertIn("linear", json.loads((self.proj / ".mcp.json").read_text())["mcpServers"])
        self.assertTrue((self.proj / ".cursor/mcp.json").exists())
        self.assertIn("linear", json.loads((self.proj / ".claude/settings.json").read_text())["enabledMcpjsonServers"])

    def test_linear_tracker_keeps_the_linear_connection(self):
        self.install()
        self.run_tool("config", "--product", "Acme", "--tracker", "linear", "--team-key", "ACM",
                      "--github-repo", "example-org/example-app", "--owner", "octocat", tool=self.installed_tool())
        self.assertIn("linear", json.loads((self.proj / ".mcp.json").read_text())["mcpServers"])
        self.assertIn("linear", json.loads((self.proj / ".claude/settings.json").read_text())["enabledMcpjsonServers"])

    def test_refuses_downgrade(self):
        self.install()
        lock = self.lock()
        lock["kit_version"] = "99.0.0"
        (self.proj / "haam.lock.json").write_text(json.dumps(lock))
        p = self.run_tool("update", "--target", str(self.proj), tool=TOOL, check=False)
        self.assertNotEqual(p.returncode, 0)


class TestLanguage(ToolTestCase):
    def kit_with_spanish(self):
        kit = self.tmp / "kit" / "template"
        shutil.copytree(KIT, kit, symlinks=True)
        es = kit / "i18n/es/docs/process"
        es.mkdir(parents=True, exist_ok=True)
        (es / "GATES.md").write_text("# Puertas\n")
        return kit / "tools/haam/haam.py"

    def test_install_in_spanish(self):
        tool = self.kit_with_spanish()
        self.run_tool("install", "--target", str(self.proj), "--language", "es", tool=tool)
        self.assertEqual((self.proj / "docs/process/GATES.md").read_text(), "# Puertas\n")
        self.assertIn("HAAM", (self.proj / "docs/process/LIFECYCLE.md").read_text())   # untranslated: English
        self.assertFalse((self.proj / "i18n").exists())
        self.assertEqual(self.lock()["language"], "es")
        self.run_tool("config", "--product", "Acme", "--team-key", "ACM", tool=self.installed_tool())
        self.assertEqual(json.loads((self.proj / "haam.config.json").read_text())["language"], "es")

    def test_english_by_default_and_unknown_refused(self):
        tool = self.kit_with_spanish()
        self.run_tool("install", "--target", str(self.proj), tool=tool)
        self.assertNotEqual((self.proj / "docs/process/GATES.md").read_text(), "# Puertas\n")
        self.assertEqual(self.lock()["language"], "en")
        p = self.run_tool("install", "--target", str(self.proj), "--language", "xx", tool=tool, check=False)
        self.assertNotEqual(p.returncode, 0)

    def test_switch_language_with_update(self):
        tool = self.kit_with_spanish()
        self.run_tool("install", "--target", str(self.proj), tool=tool)
        self.run_tool("config", "--product", "Acme", "--team-key", "ACM", "--language", "es", tool=self.installed_tool())
        self.run_tool("update", "--target", str(self.proj), "--apply", tool=tool)
        self.assertEqual((self.proj / "docs/process/GATES.md").read_text(), "# Puertas\n")
        self.assertEqual(self.lock()["language"], "es")


class TestTranslations(unittest.TestCase):
    def test_translations_keep_code_links_and_headings(self):
        p = subprocess.run([sys.executable, str(Path(__file__).parent / "i18n_check.py")], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout[-3000:])


class TestAgentsDoctorDev(ToolTestCase):
    def test_agents_links_and_moves_existing_skills(self):
        (self.proj / ".claude/skills/my-skill").mkdir(parents=True)
        (self.proj / ".claude/skills/my-skill/SKILL.md").write_text("---\nname: my-skill\ndescription: x\n---\n")
        self.install()
        self.run_tool("agents", "--apply", tool=self.installed_tool())
        self.assertTrue((self.proj / ".claude/skills").is_symlink())
        self.assertTrue((self.proj / ".grok/skills").is_symlink())
        self.assertTrue((self.proj / ".agents/skills/my-skill/SKILL.md").exists())

    def test_doctor_reports_missing_config(self):
        self.install()
        report = self.run_json("doctor", tool=self.installed_tool())
        texts = [i["text"] for s in report["sections"] for i in s["items"]]
        self.assertTrue(any(t.startswith("Kit version:") for t in texts))
        self.assertTrue(any("product_name: (not set)" in t for t in texts))
        self.assertTrue(report["next_actions"])

    def test_dev_turns_on_hook_and_env(self):
        (self.proj / ".env.example").write_text("API_URL=http://localhost\n")
        self.install()
        self.run_tool("dev", "--apply", tool=self.installed_tool())
        hooks = subprocess.run(["git", "config", "core.hooksPath"], cwd=self.proj, capture_output=True, text=True).stdout.strip()
        self.assertEqual(hooks, ".githooks")
        self.assertTrue((self.proj / ".env").exists())

    def test_protected_lists_changed_protected_files(self):
        self.install()
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "kit")
        tool = self.installed_tool()
        self.run_tool("config", "--protected", "src/auth", "--human", tool=tool)            # plain folder name: everything inside
        (self.proj / "src/auth").mkdir(parents=True)
        (self.proj / "src/auth/login.py").write_text("x = 1\n")
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "auth")
        git(self.proj, "switch", "-q", "-c", "12-move")
        git(self.proj, "mv", "src/auth/login.py", "src/login.py")             # moving it out still counts
        git(self.proj, "commit", "-qm", "move")
        res = json.loads(self.run_tool("protected", "--base", "main", "--json", tool=tool).stdout)
        self.assertIn("src/auth/login.py", res["protected"])
        self.assertEqual(self.run_tool("protected", "--base", "main", "--check", tool=tool, check=False).returncode, 1)
        p = self.run_tool("protected", "--base", "nosuch", "--check", tool=tool, check=False)
        self.assertNotEqual(p.returncode, 0)                                     # a failed comparison isn't "clean"
        self.assertIn("Couldn't compare", p.stderr)

    def test_settings_show_set_and_validate(self):
        self.install()
        tool = self.installed_tool()
        res = json.loads(self.run_tool("settings", "--json", tool=tool).stdout)
        keys = {r["key"]: r for r in res["settings"]}
        for k in ("flow", "uat", "grouping", "ci", "nightly", "review", "runner", "deploy", "deploy_approval",
                  "max_open_prs", "max_in_uat", "max_review_rounds", "max_pr_lines", "worktree_cleanup", "worktree_dir",
                  "max_worktrees", "docs_merge"):
            self.assertIn(k, keys)
            self.assertTrue(keys[k]["what"])
            for o in keys[k]["options"]:
                self.assertTrue(keys[k]["options_help"].get(o), f"{k}={o} has no explanation")
        self.assertEqual(res["required_checks"], ["ci", "secrets", "dependencies", "ai-review", "security-review",
                                                  "release-gate"])
        self.assertNotEqual(self.run_tool("settings", "--set", "ci=off", tool=tool, check=False).returncode, 0)  # owner only
        res = json.loads(self.run_tool("settings", "--set", "ci=local", "--set", "review=protected-only",
                                       "--set", "max-in-uat=4", "--human", "--json", tool=tool).stdout)
        self.assertEqual(res["required_checks"][0], "ci-local")
        self.assertEqual(res["github_variables"]["HAAM_CI"], "local")
        self.assertEqual(res["github_variables"]["HAAM_REVIEW"], "protected-only")
        cfg = json.loads((self.proj / "haam.config.json").read_text())
        self.assertEqual((cfg["ci"], cfg["max_in_uat"]), ("local", 4))
        res = json.loads(self.run_tool("settings", "--set", "ci=off", "--human", "--json", tool=tool).stdout)
        self.assertNotIn("ci", res["required_checks"])
        self.assertNotIn("ci-local", res["required_checks"])
        self.run_tool("settings", "--set", "worktree_dir=../agent-wt", "--human", tool=tool)
        self.assertEqual(json.loads((self.proj / "haam.config.json").read_text())["worktree_dir"], "../agent-wt")
        self.run_tool("settings", "--set", "max_worktrees=0", "--human", tool=tool)             # 0: no cap
        self.assertEqual(keys["docs_merge"]["value"], "owner")                                # you merge docs PRs
        self.run_tool("settings", "--set", "docs_merge=auto", "--human", tool=tool)
        self.assertEqual(json.loads((self.proj / "haam.config.json").read_text())["docs_merge"], "auto")
        self.assertNotEqual(self.run_tool("settings", "--set", "docs_merge=agents", "--human", tool=tool,
                                          check=False).returncode, 0)                          # only owner | auto
        self.assertEqual(json.loads((self.proj / "haam.config.json").read_text())["max_worktrees"], 0)
        for bad in ("ci=sometimes", "max_in_uat=0", "nosuch=1"):
            self.assertNotEqual(self.run_tool("settings", "--set", bad, "--human", tool=tool, check=False).returncode, 0, bad)
        self.assertNotEqual(self.run_tool("settings", "--set", "grouping=release", "--set", "flow=checks-first",
                                          "--human", tool=tool, check=False).returncode, 0)
        # The older ci-settings command still works
        self.run_tool("ci-settings", "--review", "github", "--human", tool=tool)
        self.assertEqual(json.loads((self.proj / "haam.config.json").read_text())["review"], "github")

    def test_settings_team_mode_needs_the_team_and_the_owner(self):
        """mode: team counts team_github at the gates beside the owner: it needs both, and the logins must be logins."""
        self.install()
        tool = self.installed_tool()
        cfg_of = lambda: json.loads((self.proj / "haam.config.json").read_text())
        res = json.loads(self.run_tool("settings", "--json", tool=tool).stdout)
        keys = {r["key"]: r for r in res["settings"]}
        self.assertEqual((keys["mode"]["value"], keys["mode"]["group"]), ("owner", "Team"))
        self.assertEqual(res["team_github"], [])
        self.run_tool("config", "--owner", "octo-owner", tool=tool)
        p = self.run_tool("settings", "--set", "mode=team", "--human", tool=tool, check=False)
        self.assertNotEqual(p.returncode, 0)                                       # no team yet
        self.assertIn("team_github", p.stderr)
        p = self.run_tool("settings", "--set", "team_github=alice,not a login", "--human", tool=tool, check=False)
        self.assertNotEqual(p.returncode, 0)
        res = json.loads(self.run_tool("settings", "--set", "team_github=alice,@bob,alice", "--set", "mode=team",
                                       "--human", "--json", tool=tool).stdout)
        self.assertEqual((cfg_of()["mode"], cfg_of()["team_github"]), ("team", ["alice", "bob"]))
        self.assertEqual(res["team_github"], ["alice", "bob"])
        p = self.run_tool("settings", "--set", "team_github=", "--human", tool=tool, check=False)
        self.assertNotEqual(p.returncode, 0)                                       # team mode can't empty the team
        self.assertEqual(cfg_of()["team_github"], ["alice", "bob"])
        self.assertIn("team_github        alice, bob", self.run_tool("settings", tool=tool).stdout)
        self.run_tool("settings", "--set", "mode=owner", "--human", tool=tool)
        self.run_tool("settings", "--set", "team_github=", "--human", tool=tool)   # back in owner mode it may
        self.assertEqual(cfg_of()["team_github"], [])
        cfg = cfg_of()
        cfg["product_owner_github"] = ""
        (self.proj / "haam.config.json").write_text(json.dumps(cfg))
        p = self.run_tool("settings", "--set", "team_github=alice", "--set", "mode=team", "--human", tool=tool,
                          check=False)
        self.assertNotEqual(p.returncode, 0)                                       # nobody counts without an owner
        self.assertIn("owner", p.stderr)

    def test_deploy_approvers_add_the_team_in_team_mode_up_to_six(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("haam_mod", TOOL)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        cfg = {"product_owner_github": "own", "backup_approvers_github": ["bak"], "team_github": ["a", "@B", "own"]}
        self.assertEqual(mod.deploy_approvers(dict(cfg)), ["own", "bak"])          # owner mode: not the team
        self.assertEqual(mod.deploy_approvers(dict(cfg, mode="team")), ["own", "bak", "a", "B"])
        rep = mod.Report()
        many = dict(cfg, mode="team", team_github=[f"dev{i}" for i in range(8)])
        self.assertEqual(len(mod.deploy_approvers(many, rep)), 6)                 # GitHub takes at most 6
        self.assertIn("at most 6", json.dumps(rep.sections))

    @unittest.skipUnless(shutil.which("jq"), "needs jq")
    def test_review_overrule_counts_the_team_only_in_team_mode(self):
        """review.yml's own jq filter: who may add ai-review-overruled."""
        text = (KIT / ".github/workflows/review.yml").read_text()
        filt = re.search(r"\| jq -r '(def l:.*?)' 2>/dev/null", text, re.S).group(1)
        def who(cfg):
            p = subprocess.run(["jq", "-r", filt], input=json.dumps(cfg), capture_output=True, text=True, check=True)
            return p.stdout.split()
        cfg = {"product_owner_github": "Own", "backup_approvers_github": ["bak"], "team_github": ["@Dev"]}
        self.assertEqual(who(cfg), ["own", "bak"])
        self.assertEqual(who(dict(cfg, mode="team")), ["own", "bak", "dev"])
        self.assertEqual(who({"team_github": ["dev"], "mode": "team"}), [])         # no owner: nobody

    def test_settings_window_counts_at_once_everywhere_and_ends_by_itself(self):
        import datetime
        self.install()
        tool = self.installed_tool()
        self.run_tool("config", "--product", "Acme", "--max-in-uat", "10", tool=tool)
        win = self.proj / ".git" / "haam-settings-window.json"
        cfg_before = (self.proj / "haam.config.json").read_text()
        day = str(datetime.date.today() + datetime.timedelta(days=5))
        self.assertNotEqual(self.run_tool("settings", "--set", "max_in_uat=100", "--until", day, tool=tool,
                                          check=False).returncode, 0)                 # the owner's choice only
        self.run_tool("settings", "--set", "max_in_uat=100", "--until", day, "--human", tool=tool)
        self.assertEqual((self.proj / "haam.config.json").read_text(), cfg_before)     # the file isn't touched
        w = json.loads(win.read_text())["max_in_uat"]
        self.assertEqual((w["value"], w["until"]), (100, day))
        self.assertTrue(w["set_at"])
        res = json.loads(self.run_tool("settings", "--json", tool=tool).stdout)
        row = next(r for r in res["settings"] if r["key"] == "max_in_uat")
        self.assertEqual((row["value"], row["configured"], row["window"]["until"]), (100, 10, day))
        self.assertIn(f"max_in_uat 100 until {day}", self.run_tool("settings", tool=tool).stdout)
        self.assertIn(f"Settings window on this computer: max_in_uat 100 until {day}",
                      self.run_tool("doctor", tool=tool, check=False).stdout)
        # An agent's worktree reads it too (the common git dir), but can't open or end one
        git(self.proj, "worktree", "add", "-q", "-b", "agent-x", str(self.tmp / "wt"))
        res = json.loads(self.run_tool("settings", "--json", tool=tool, cwd=self.tmp / "wt").stdout)
        self.assertEqual(next(r for r in res["settings"] if r["key"] == "max_in_uat")["value"], 100)
        for args in (("--set", "max_in_uat=5", "--until", day), ("--clear-window", "max_in_uat")):
            p = self.run_tool("settings", *args, "--human", tool=tool, cwd=self.tmp / "wt", check=False)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("agent's worktree", p.stderr)
        # A date and time (local); not in the past; only for the limits
        tomorrow = str(datetime.date.today() + datetime.timedelta(days=1))
        self.run_tool("settings", "--set", "max_pr_lines=900", "--until", f"{tomorrow} 08:30", "--human", tool=tool)
        self.assertEqual(json.loads(win.read_text())["max_pr_lines"]["until"], f"{tomorrow}T08:30")
        for args in (("--set", "max_in_uat=5", "--until", "2020-01-01"), ("--set", "max_in_uat=5", "--until", "soon"),
                     ("--set", "flow=checks-first", "--until", day), ("--clear-window", "flow"),
                     ("--set", "max_in_uat=5", "--set", "ci=off", "--until", day)):
            self.assertNotEqual(self.run_tool("settings", *args, "--human", tool=tool, check=False).returncode, 0, args)
        p = self.run_tool("settings", "--set", "flow=checks-first", "--until", day, "--human", tool=tool, check=False)
        self.assertIn("only for the limits", p.stderr)
        # An ended window is ignored, and dropped on the next write
        data = json.loads(win.read_text())
        data["max_in_uat"]["until"] = "2020-01-01T10:00"
        win.write_text(json.dumps(data))
        res = json.loads(self.run_tool("settings", "--json", tool=tool).stdout)
        self.assertEqual(next(r for r in res["settings"] if r["key"] == "max_in_uat")["value"], 10)
        self.assertEqual(list(res["windows"]), ["max_pr_lines"])
        self.run_tool("settings", "--set", "max_open_prs=40", "--until", day, "--human", tool=tool)
        self.assertEqual(sorted(json.loads(win.read_text())), ["max_open_prs", "max_pr_lines"])
        # Ended early, one at a time
        self.run_tool("settings", "--clear-window", "max_pr_lines", "--clear-window", "max_open_prs", "--human",
                      tool=tool)
        self.assertFalse(win.exists())
        self.assertEqual(json.loads(self.run_tool("settings", "--json", tool=tool).stdout)["windows"], {})
        self.assertEqual((self.proj / "haam.config.json").read_text(), cfg_before)

    def test_dev_keeps_the_repositorys_own_git_hooks(self):
        self.install()
        hooks = self.proj / ".git/hooks"
        (hooks / "pre-push").write_text("#!/bin/sh\necho own guard\n")
        (hooks / "pre-push").chmod(0o755)
        hooks_path = lambda: subprocess.run(["git", "config", "core.hooksPath"], cwd=self.proj, capture_output=True,
                                            text=True).stdout.strip()
        # Already switched on the old way: the tool moves to the chained hook so pre-push runs again
        git(self.proj, "config", "core.hooksPath", ".githooks")
        self.assertIn("switching off this repository's own hooks",
                      self.run_tool("doctor", tool=self.installed_tool(), check=False).stdout)
        self.run_tool("dev", "--apply", tool=self.installed_tool())
        self.assertEqual(hooks_path(), "")
        self.assertIn(".githooks/pre-commit", (hooks / "pre-commit").read_text())
        self.assertEqual((hooks / "pre-push").read_text(), "#!/bin/sh\necho own guard\n")   # untouched
        self.assertIn("commit secret hook on", self.run_tool("doctor", tool=self.installed_tool(), check=False).stdout)
        # Running it again changes nothing
        self.run_tool("hooks", "--apply", tool=self.installed_tool())
        self.assertEqual(hooks_path(), "")
        # The project's own pre-commit is never edited: the tool says what line to add
        (hooks / "pre-commit").write_text("#!/bin/sh\necho own pre-commit\n")
        out = self.run_tool("hooks", "--apply", tool=self.installed_tool()).stdout
        self.assertIn("add this line", out)
        self.assertEqual((hooks / "pre-commit").read_text(), "#!/bin/sh\necho own pre-commit\n")
        # ...and a scan that's on through core.hooksPath is never switched off on the way
        git(self.proj, "config", "core.hooksPath", ".githooks")
        self.run_tool("hooks", "--apply", tool=self.installed_tool())
        self.assertEqual(hooks_path(), ".githooks")
        # The line it suggests must not fail commits on a branch without the kit
        line = re.search(r"add this line to .*?: (t=\$\(.+?fi)", out).group(1)
        (hooks / "pre-commit").write_text("#!/bin/sh\n" + line + "\n")
        (hooks / "pre-commit").chmod(0o755)
        git(self.proj, "config", "--unset", "core.hooksPath")
        git(self.proj, "switch", "-q", "--orphan", "bare")
        (self.proj / "x.txt").write_text("x\n")
        git(self.proj, "add", "x.txt")
        git(self.proj, "commit", "-qm", "no kit here")                    # succeeds

    @unittest.skipUnless(shutil.which("gitleaks"), "gitleaks not installed")
    def test_commit_hook_blocks_a_key(self):
        self.install()
        self.run_tool("dev", "--apply", tool=self.installed_tool())
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "install haam")
        (self.proj / "leak.py").write_text('key = "AKIA4XN7PQ2LMZ8RT6WB"\n')
        git(self.proj, "add", "leak.py")
        p = subprocess.run(["git", "commit", "-qm", "leak"], cwd=self.proj, capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        # The agent hook blocks too (exit code 2), even for a file added in the same command
        hook_in = json.dumps({"tool_input": {"command": "git add new.py && git commit -m x"}})
        (self.proj / "new.py").write_text('aws_secret_access_key = "9fQx2LmZ7pRt4WvB8nKc3HyJ6sDa1GuE5oTiXqAz"\n')
        h = subprocess.run(["bash", ".claude/hooks/block-secrets.sh"], cwd=self.proj, input=hook_in, text=True,
                           capture_output=True, env={**self.env, "CLAUDE_PROJECT_DIR": str(self.proj)})
        self.assertEqual(h.returncode, 2)


class TestGitHub(ToolTestCase):
    def setUp(self):
        super().setUp()
        bin_dir = self.tmp / "bin"
        install_fake_gh(bin_dir)
        self.log = self.tmp / "gh.log"
        self.env = {**self.env, "PATH": f"{bin_dir}{os.pathsep}{self.env['PATH']}", "FAKE_GH_LOG": str(self.log)}
        self.install()
        self.run_tool("config", "--product", "Acme", "--team-key", "ACM", "--github-repo", "example-org/example-app",
                      "--owner", "octocat", "--production-url", "https://acme.example", tool=self.installed_tool())

    def requests(self):
        if not self.log.exists():
            return []
        return [json.loads(l) for l in self.log.read_text().splitlines()]

    def writes(self):
        out = []
        for r in self.requests():
            a = r["args"]
            if a[:2] in (["label", "create"], ["variable", "set"]):
                out.append(r)
            elif a and a[0] == "api" and "-X" in a and a[a.index("-X") + 1] != "GET":
                out.append(r)
        return out

    def test_plan_changes_nothing(self):
        out = self.run_tool("github", tool=self.installed_tool()).stdout
        self.assertIn("will create", out)
        self.assertEqual(self.writes(), [])

    def test_apply_sends_expected_configuration(self):
        self.run_tool("github", "--apply", tool=self.installed_tool())
        writes = self.writes()
        ruleset = next(json.loads(r["body"]) for r in writes if r["args"][-1] == "-" and "rulesets" in " ".join(r["args"]))
        types = [r["type"] for r in ruleset["rules"]]
        self.assertEqual(types, ["deletion", "non_fast_forward", "pull_request", "required_status_checks"])
        checks = [c["context"] for c in ruleset["rules"][3]["parameters"]["required_status_checks"]]
        self.assertEqual(checks, ["ci", "secrets", "dependencies", "ai-review", "security-review", "release-gate"])
        # Agents work under the owner's (admin) login: admins bypass only via a PR, and no "up to date" re-runs
        self.assertEqual(ruleset["bypass_actors"][0]["bypass_mode"], "pull_request")
        self.assertFalse(ruleset["rules"][3]["parameters"]["strict_required_status_checks_policy"])
        env = next(json.loads(r["body"]) for r in writes if any(x.endswith("environments/production") for x in r["args"]))
        self.assertEqual(env["reviewers"], [{"type": "User", "id": 583231}])
        created = [r["args"][2] for r in writes if r["args"][:2] == ["label", "create"]]
        self.assertEqual(sorted(created), ["ai-review-overruled", "epic-build", "gate-override", "human-review",
                                           "owner-test", "partly-verified", "spot-check", "uat:skip",
                                           "verified-by-agents", "verify-failed", "verifying"])   # uat agents-verify
        patch = [json.loads(r["body"]) for r in writes if "PATCH" in r["args"] and r["body"] and "allow_auto_merge" in r["body"]]
        self.assertEqual(patch, [{"allow_auto_merge": True}])           # the no-UAT lane's auto-merge
        # Secrets are never set by the tool
        self.assertFalse([r for r in self.requests() if r["args"][:2] == ["secret", "set"]])

    def test_settings_apply_syncs_github(self):
        rs = self.tmp / "ruleset.json"
        rs.write_text(json.dumps({"id": 1, "name": "HAAM main protection", "target": "branch", "enforcement": "active",
                                  "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
                                  "bypass_actors": [], "rules": [{"type": "required_status_checks", "parameters": {
                                      "required_status_checks": [{"context": c} for c in
                                                                 ["ci", "secrets", "my-check", "release-gate"]]}}]}))
        self.env = {**self.env, "FAKE_GH_RULESET": str(rs)}
        self.run_tool("settings", "--set", "ci=local", "--set", "nightly=off", "--apply", "--human", tool=self.installed_tool())
        put = next(json.loads(r["body"]) for r in self.writes() if "rulesets/1" in " ".join(r["args"]))
        checks = [c["context"] for c in put["rules"][0]["parameters"]["required_status_checks"]]
        self.assertIn("my-check", checks)                                     # the project's own check stays
        self.assertIn("ci-local", checks)
        self.assertNotIn("ci", checks)
        sets = [r["args"][2:5] for r in self.requests() if r["args"][:2] == ["variable", "set"]]
        self.assertIn(["HAAM_CI", "--body", "local"], sets)
        self.assertIn(["HAAM_NIGHTLY", "--body", "off"], sets)

    def test_settings_apply_lets_the_team_approve_deploys_in_team_mode(self):
        self.env = {**self.env, "FAKE_GH_ENV_REVIEWERS": "1"}
        self.run_tool("settings", "--set", "team_github=octo-dev,octo-qa", "--set", "mode=team", "--apply", "--human",
                      tool=self.installed_tool())
        envs = [json.loads(r["body"]) for r in self.writes() if any(x.endswith("environments/production") for x in r["args"])]
        self.assertEqual(len(envs[-1]["reviewers"]), 3)                       # the owner and the two team members
        users = [x for r in self.requests() for x in r["args"] if x.startswith("users/")]
        self.assertEqual(users, ["users/octocat", "users/octo-dev", "users/octo-qa"])

    def test_existing_ruleset_is_merged_not_overwritten(self):
        rs = self.tmp / "ruleset.json"
        rs.write_text(json.dumps({"id": 1, "name": "HAAM main protection", "target": "branch", "enforcement": "active",
                                  "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
                                  "bypass_actors": [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
                                  "rules": [{"type": "deletion"},
                                            {"type": "pull_request", "parameters": {"required_approving_review_count": 2}},
                                            {"type": "required_status_checks", "parameters": {
                                                "strict_required_status_checks_policy": True,
                                                "required_status_checks": [{"context": "ci"}, {"context": "my-check"}]}}]}))
        self.env = {**self.env, "FAKE_GH_RULESET": str(rs)}
        out = self.run_tool("github", tool=self.installed_tool()).stdout
        self.assertIn("push straight to main", out)
        self.assertIn("up to date before merging", out)
        self.assertFalse([w for w in self.writes() if "rulesets" in " ".join(w["args"])])
        self.run_tool("github", "--apply", tool=self.installed_tool())
        put = next(json.loads(r["body"]) for r in self.writes() if "rulesets/1" in " ".join(r["args"]))
        rules = {r["type"]: r for r in put["rules"]}
        self.assertIn("non_fast_forward", rules)                                            # added
        self.assertEqual(rules["pull_request"]["parameters"]["required_approving_review_count"], 2)  # kept
        checks = [c["context"] for c in rules["required_status_checks"]["parameters"]["required_status_checks"]]
        self.assertIn("my-check", checks)
        self.assertIn("release-gate", checks)
        self.assertEqual(put["bypass_actors"][0]["bypass_mode"], "always")                 # the project's choice
        # --reset replaces it with the defaults
        self.log.unlink()
        self.run_tool("github", "--apply", "--reset", tool=self.installed_tool())
        put = next(json.loads(r["body"]) for r in self.writes() if "rulesets/1" in " ".join(r["args"]))
        self.assertEqual(put["bypass_actors"][0]["bypass_mode"], "pull_request")

    def test_environment_without_reviewers_when_the_plan_refuses(self):
        self.env = {**self.env, "FAKE_GH_ENV_422": "1", "FAKE_GH_PRIVATE": "1"}
        out = self.run_tool("github", "--apply", tool=self.installed_tool()).stdout
        self.assertIn("without a required approver", out)
        envs = [json.loads(r["body"]) for r in self.writes() if any(x.endswith("environments/production") for x in r["args"])]
        self.assertEqual(envs[-1]["reviewers"], [])
        policies = [r for r in self.writes() if any(x.endswith("deployment-branch-policies") for x in r["args"])]
        self.assertTrue(policies)                                   # still deploys only from main


class TestLinear(ToolTestCase):
    def setUp(self):
        super().setUp()
        self.fake = FakeLinear()
        self.env = {**self.env, "HAAM_LINEAR_API": self.fake.url}
        self.install()
        self.run_tool("config", "--product", "Acme", "--team-key", "ACM", "--github-repo", "example-org/example-app",
                      "--owner", "octocat", tool=self.installed_tool())

    def tearDown(self):
        self.fake.close()
        super().tearDown()

    def test_no_key_without_terminal_asks_human(self):
        out = self.run_tool("linear", tool=self.installed_tool()).stdout
        self.assertIn("[YOU, in your terminal]", out)
        self.assertEqual(self.fake.calls, [])

    def test_plan_then_apply_then_idempotent(self):
        env = {**self.env, "LINEAR_API_KEY": GOOD_KEY}
        self.run_tool("linear", tool=self.installed_tool(), env=env)
        self.assertEqual(self.fake.mutations(), [])
        out = self.run_tool("linear", "--apply", tool=self.installed_tool(), env=env).stdout
        self.assertIn("Todo renamed to Ready", out)
        self.assertIn("Triage turned on", out)
        self.assertIn("override-followup created", out)
        names = {s["name"] for s in self.fake.state["team"]["states"]["nodes"]}
        for n in ("Triage", "Discovery", "Decision", "Backlog", "Ready", "In Progress", "In Review", "UAT",
                  "Deploying", "Done", "Parked", "Canceled"):
            self.assertIn(n, names)
        self.assertTrue(all(c["auth"] == GOOD_KEY for c in self.fake.calls))
        before = len(self.fake.mutations())
        self.run_tool("linear", "--apply", tool=self.installed_tool(), env=env)
        self.assertEqual(len(self.fake.mutations()), before)

    def test_bad_key_fails_cleanly(self):
        env = {**self.env, "LINEAR_API_KEY": "wrong"}
        out = self.run_tool("linear", tool=self.installed_tool(), env=env).stdout
        self.assertIn("Authentication required", out)

    def test_linear_api_override_is_local_only(self):
        code = ("import runpy,sys; sys.argv=['haam']; "
                "g=runpy.run_path(sys.argv[0] if False else %r, run_name='not_main'); print(g['LINEAR_API'])" % str(TOOL))
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                             env={**self.env, "HAAM_LINEAR_API": "https://evil.example/graphql"}).stdout.strip()
        self.assertEqual(out, "https://api.linear.app/graphql")

class TestGitHubProjects(ToolTestCase):
    def setUp(self):
        super().setUp()
        bin_dir = self.tmp / "bin"
        install_fake_gh_projects(bin_dir)
        self.state = self.tmp / "gh-state.json"
        self.env = {**self.env, "PATH": f"{bin_dir}{os.pathsep}{self.env['PATH']}", "FAKE_GH_STATE": str(self.state)}
        self.install()
        self.run_tool("config", "--product", "Acme", "--tracker", "github", "--team-key", "ACM",
                      "--github-repo", "example-org/example-app", "--owner", "octocat", tool=self.installed_tool())

    def gh_state(self):
        return json.loads(self.state.read_text()) if self.state.exists() else {}

    def tool(self, *args, **kw):
        return self.run_tool(*args, tool=self.installed_tool(), **kw)

    def setup_board(self):
        self.tool("github-project", "--apply")

    def test_plan_changes_nothing(self):
        out = self.tool("github-project").stdout
        self.assertIn("will create", out)
        self.assertEqual(self.gh_state().get("projects", []), [])

    def test_apply_creates_board_statuses_priority_labels(self):
        out = self.tool("github-project", "--apply").stdout
        self.assertIn("created and linked", out)
        st = self.gh_state()
        self.assertEqual(len(st["projects"]), 1)
        fields = {f["name"]: [o["name"] for o in f["options"]] for f in st["projects"][0]["fields"]}
        self.assertEqual(fields["Status"], ["Triage", "Discovery", "Decision", "Backlog", "Ready", "In Progress",
                                            "In Review", "UAT", "Deploying", "Done", "Parked", "Canceled"])
        self.assertEqual(fields["Priority"], ["Urgent", "High", "Medium", "Low"])
        for lab in ("stream:idea", "stream:feature", "stream:bug", "agent-ready", "human-only", "override-followup"):
            self.assertIn(lab, st["labels"])
        cfg = json.loads((self.proj / "haam.config.json").read_text())
        self.assertEqual(cfg["github_project_number"], 1)
        # Second run finds the board and changes nothing
        again = self.tool("github-project", "--apply").stdout
        self.assertIn("Status has the 12 HAAM statuses", again)
        self.assertEqual(len(self.gh_state()["projects"]), 1)

    def test_issue_lifecycle_and_guards(self):
        self.setup_board()
        r = json.loads(self.tool("issue", "create", "--stream", "idea", "--title", "Bulk invite", "--json").stdout)
        self.assertEqual(r["status"], "Triage")
        n = r["number"]
        # Can't claim something that isn't Ready
        p = self.tool("issue", "claim", str(n), check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("not Ready", p.stderr)
        # Human-only moves need --human
        self.tool("issue", "status", str(n), "Decision")
        p = self.tool("issue", "status", str(n), "Backlog", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.tool("issue", "status", str(n), "Backlog", "--human")
        p = self.tool("issue", "label", str(n), "--add", "agent-ready", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.tool("issue", "label", str(n), "--add", "agent-ready", "--add", "stream:feature", "--remove", "stream:idea", "--human")
        self.tool("issue", "status", str(n), "Ready")
        self.tool("issue", "priority", str(n), "High")
        queue = json.loads(self.tool("issue", "list", "--status", "Ready", "--unassigned", "--label", "agent-ready", "--json").stdout)
        self.assertEqual([i["number"] for i in queue["items"]], [n])
        # Claim: assigns, moves, comments; a second claim is refused
        self.tool("issue", "claim", str(n), "--tool", "Claude Code", "--machine", "laptop")
        view = json.loads(self.tool("issue", "view", str(n), "--json").stdout)["issue"]
        self.assertEqual(view["status"], "In Progress")
        self.assertEqual(view["assignees"], ["tester"])
        self.assertEqual(view["priority"], "High")
        self.assertIn("stream:feature", view["labels"])
        self.assertTrue(any("Claimed by @tester via Claude Code on laptop" in c["body"] for c in self.gh_state()["comments"]))
        p = self.tool("issue", "claim", str(n), check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("already claimed", p.stderr)
        # Close only with --human
        self.assertNotEqual(self.tool("issue", "close", str(n), check=False).returncode, 0)
        self.tool("issue", "close", str(n), "--human")
        self.assertEqual(self.gh_state()["issues"][str(n)]["state"], "CLOSED")

    def test_assess_and_spec_claims_block_other_chats(self):
        self.setup_board()
        n = json.loads(self.tool("issue", "create", "--stream", "idea", "--title", "Bulk invite", "--json").stdout)["number"]
        # Chat A claims the assessment; chat B (same GitHub user) is refused
        r = json.loads(self.tool("issue", "claim", str(n), "--for", "assess", "--tool", "Claude Code", "--json").stdout)
        token = r["claim"]
        view = json.loads(self.tool("issue", "view", str(n), "--json").stdout)["issue"]
        self.assertEqual(view["status"], "Discovery")
        self.assertIn("claimed", view["labels"])
        p = self.tool("issue", "claim", str(n), "--for", "assess", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("already claimed", p.stderr)
        # B can't move it or release it; A can, with its claim id
        self.assertNotEqual(self.tool("issue", "status", str(n), "Decision", check=False).returncode, 0)
        p = self.tool("issue", "release", str(n), "--status", "Decision", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("another chat", p.stderr)
        self.tool("issue", "release", str(n), "--claim", token, "--status", "Decision")
        view = json.loads(self.tool("issue", "view", str(n), "--json").stdout)["issue"]
        self.assertEqual(view["status"], "Decision")
        self.assertNotIn("claimed", view["labels"])
        self.assertEqual(view["assignees"], [])
        # Spec: only from Backlog; the claim keeps the build away until it's released
        self.assertNotEqual(self.tool("issue", "claim", str(n), "--for", "spec", check=False).returncode, 0)
        self.tool("issue", "status", str(n), "Backlog", "--human")
        token = json.loads(self.tool("issue", "claim", str(n), "--for", "spec", "--json").stdout)["claim"]
        self.tool("issue", "label", str(n), "--add", "agent-ready", "--human")
        self.tool("issue", "status", str(n), "Ready", "--claim", token)
        p = self.tool("issue", "claim", str(n), check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("already claimed", p.stderr)
        self.tool("issue", "release", str(n), "--claim", token)
        self.tool("issue", "claim", str(n))                                    # now it can be built
        # A race: another chat's claim lands just before ours, so ours withdraws
        m = json.loads(self.tool("issue", "create", "--stream", "idea", "--title", "Dark mode", "--json").stdout)["number"]
        st = self.gh_state()
        st["race_claim"] = "🤖 Claimed by @tester via Cursor to assess it · claim abcdef"
        self.state.write_text(json.dumps(st))
        p = self.tool("issue", "claim", str(m), "--for", "assess", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("a moment earlier", p.stderr)
        self.assertTrue(any("withdrawn" in c["body"] for c in self.gh_state()["comments"]))

    def test_required_issue_fields_on_create(self):
        self.setup_board()
        st = self.gh_state()
        st["projects"][0]["fields"] += [
            {"id": "F_area", "name": "Area", "options": [{"id": "O_b", "name": "Billing"}, {"id": "O_w", "name": "Wallet"}]},
            {"id": "F_kind", "name": "Kind", "options": [{"id": "O_f", "name": "Feature"}, {"id": "O_x", "name": "Fix"}]},
            {"id": "F_code", "name": "Code check", "options": [{"id": "O_y", "name": "Yes"}, {"id": "O_n", "name": "No"}]}]
        self.state.write_text(json.dumps(st))
        self.assertNotEqual(self.tool("config", "--required-fields", "Area,Kind,Code check", check=False).returncode, 0)
        self.tool("config", "--required-fields", "Area,Kind,Code check", "--human")
        cfg = json.loads((self.proj / "haam.config.json").read_text())
        self.assertEqual(cfg["required_issue_fields"], ["Area", "Kind", "Code check"])
        before = len(self.gh_state()["issues"])
        p = self.tool("issue", "create", "--stream", "bug", "--title", "Missing fields", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("Area", p.stderr)
        self.assertEqual(len(self.gh_state()["issues"]), before)
        r = json.loads(self.tool("issue", "create", "--stream", "bug", "--title", "With fields",
                                 "--field", "Area=Billing", "--field", "Kind=Fix", "--field", "Code check=Yes",
                                 "--json").stdout)
        self.assertEqual(r["fields"]["Area"], "Billing")
        # Epics drop Code check unless required_epic_fields says otherwise
        epic = json.loads(self.tool("issue", "create", "--epic", "--stream", "idea", "--title", "Epic",
                                    "--field", "Area=Wallet", "--field", "Kind=Feature", "--json").stdout)
        self.assertNotIn("Code check", epic.get("fields") or {})
        p = self.tool("issue", "create", "--epic", "--stream", "idea", "--title", "No area", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("Area", p.stderr)

    def test_custom_board_fields(self):
        self.setup_board()
        st = self.gh_state()
        today = __import__("datetime").date.today()
        st["projects"][0]["fields"] += [
            {"id": "F_area", "name": "Area", "options": [{"id": "O_b", "name": "Billing"}, {"id": "O_w", "name": "Wallet"}]},
            {"id": "F_est", "name": "Estimate", "type": "NUMBER"},
            {"id": "F_due", "name": "Due", "type": "DATE"},
            {"id": "F_note", "name": "Customer", "type": "TEXT"},
            {"id": "F_spr", "name": "Sprint", "type": "ITERATION", "iterations": [
                {"id": "I1", "title": "Sprint 1", "startDate": str(today - __import__("datetime").timedelta(days=3)), "duration": 14},
                {"id": "I2", "title": "Sprint 2", "startDate": str(today + __import__("datetime").timedelta(days=11)), "duration": 14}]},
            {"id": "F_rev", "name": "Reviewers", "type": "REVIEWERS"}]
        self.state.write_text(json.dumps(st))
        fields = json.loads(self.tool("issue", "fields", "--json").stdout)["fields"]
        self.assertEqual([f["name"] for f in fields], ["Area", "Estimate", "Due", "Customer", "Sprint"])
        self.assertEqual(fields[0]["options"], ["Billing", "Wallet"])
        r = json.loads(self.tool("issue", "create", "--stream", "bug", "--title", "Refund rounding", "--field", "area=billing",
                                 "--field", "Estimate=3", "--field", "Due=2026-11-30", "--field", "Customer=Acme Ltd",
                                 "--field", "Sprint=@current", "--json").stdout)
        self.assertEqual(r["fields"], {"Area": "Billing", "Estimate": "3", "Due": "2026-11-30", "Customer": "Acme Ltd",
                                       "Sprint": "Sprint 1"})
        view = json.loads(self.tool("issue", "view", str(r["number"]), "--json").stdout)["issue"]
        self.assertEqual(view["fields"], {"Area": "Billing", "Estimate": 3, "Due": "2026-11-30", "Customer": "Acme Ltd",
                                          "Sprint": "Sprint 1"})
        self.assertEqual(view["status"], "Triage")
        # A wrong value is refused before anything is created
        before = len(self.gh_state()["issues"])
        for bad, msg in (("Area=Payments", "options: Billing, Wallet"), ("Estimate=lots", "takes a number"),
                         ("Due=30/11", "YYYY-MM-DD"), ("Colour=red", "no field 'Colour'"), ("Status=Done", "issue status"),
                         ("Reviewers=me", "filled in by GitHub"), ("Area", "NAME=VALUE"), ("Sprint=Sprint 9", "Sprint 1, Sprint 2")):
            p = self.tool("issue", "create", "--title", "x", "--field", bad, check=False)
            self.assertNotEqual(p.returncode, 0, bad)
            self.assertIn(msg, p.stderr, bad)
        self.assertEqual(len(self.gh_state()["issues"]), before)
        # Edit and clear; list filters by a field
        self.tool("issue", "edit", str(r["number"]), "--field", "Area=Wallet", "--field", "Customer=")
        view = json.loads(self.tool("issue", "view", str(r["number"]), "--json").stdout)["issue"]
        self.assertEqual(view["fields"].get("Area"), "Wallet")
        self.assertNotIn("Customer", view["fields"])
        other = json.loads(self.tool("issue", "create", "--title", "Other", "--json").stdout)["number"]
        listed = json.loads(self.tool("issue", "list", "--field", "Area=wallet", "--json").stdout)["items"]
        self.assertEqual([i["number"] for i in listed], [r["number"]])
        self.assertNotIn(other, [i["number"] for i in listed])

    def test_spike_claims_and_owner_mode_labels(self):
        self.setup_board()
        n = json.loads(self.tool("issue", "create", "--stream", "idea", "--title", "Voice notes", "--json").stdout)["number"]
        p = self.tool("issue", "label", str(n), "--add", "mode:prototype", check=False)
        self.assertNotEqual(p.returncode, 0)                                   # the owner's decision
        self.tool("issue", "label", str(n), "--add", "mode:prototype", "--human")
        r = json.loads(self.tool("issue", "claim", str(n), "--for", "spike", "--json").stdout)
        self.assertEqual(r["phase"], "spike")
        view = json.loads(self.tool("issue", "view", str(n), "--json").stdout)["issue"]
        self.assertEqual(view["status"], "Discovery")
        self.assertIn("claimed", view["labels"])
        self.assertTrue(any("to build a prototype" in c["body"] for c in self.gh_state()["comments"]))
        self.assertNotEqual(self.tool("issue", "claim", str(n), "--for", "assess", check=False).returncode, 0)
        self.tool("issue", "release", str(n), "--claim", r["claim"])
        self.tool("issue", "status", str(n), "Ready")
        self.assertNotEqual(self.tool("issue", "claim", str(n), "--for", "spike", check=False).returncode, 0)

    def test_epics_group_issues_and_cant_be_built(self):
        self.setup_board()
        mk = lambda *a: json.loads(self.tool("issue", "create", *a, "--json").stdout)
        a = mk("--stream", "idea", "--title", "Export to CSV")["number"]
        b = mk("--stream", "bug", "--title", "Export button missing on mobile")["number"]
        loose = mk("--stream", "idea", "--title", "Dark mode")["number"]
        # Only epics can be parents
        self.assertNotEqual(self.tool("issue", "link", str(a), "--parent", str(loose), check=False).returncode, 0)
        epic = mk("--stream", "idea", "--epic", "--title", "Reporting")["number"]
        self.assertIn("epic", self.gh_state()["issues"][str(epic)]["labels"])
        self.tool("issue", "link", str(a), "--parent", str(epic))
        self.tool("issue", "link", str(b), "--parent", str(epic))
        c = mk("--stream", "feature", "--title", "Scheduled reports", "--parent", str(epic))
        self.assertEqual(c["parent"], epic)
        kids = json.loads(self.tool("issue", "children", str(epic), "--json").stdout)
        self.assertEqual(sorted(k["number"] for k in kids["children"]), sorted([a, b, c["number"]]))
        self.assertEqual(kids["done"], 0)
        loose_items = json.loads(self.tool("issue", "list", "--no-parent", "--no-label", "epic", "--json").stdout)["items"]
        self.assertEqual([i["number"] for i in loose_items], [loose])
        self.assertEqual(json.loads(self.tool("issue", "view", str(a), "--json").stdout)["issue"]["parent"], epic)
        # Epics are never built themselves, and don't nest
        self.tool("issue", "status", str(epic), "Ready")
        p = self.tool("issue", "claim", str(epic), check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("is an epic", p.stderr)
        other = mk("--stream", "idea", "--epic", "--title", "Other")["number"]
        self.assertNotEqual(self.tool("issue", "link", str(other), "--parent", str(epic), check=False).returncode, 0)
        self.assertNotEqual(self.tool("issue", "create", "--epic", "--parent", str(epic), "--title", "Nested",
                                      check=False).returncode, 0)
        # Sub-issues added in GitHub's own UI (not on the board) still count
        st = self.gh_state()
        st["issues"][str(st["next_issue"])] = {"id": "I_web", "title": "Added in the browser", "body": "", "state": "OPEN",
                                               "url": "u", "labels": [], "assignees": [], "created": "2026-01-02T00:00:00Z",
                                               "parent": epic}
        st["next_issue"] += 1
        Path(self.env["FAKE_GH_STATE"]).write_text(json.dumps(st))
        kids = json.loads(self.tool("issue", "children", str(epic), "--json").stdout)
        self.assertEqual(len(kids["children"]), 4)
        self.assertTrue(any(k.get("not_on_board") for k in kids["children"]))
        # Rewrite and move out
        self.tool("issue", "edit", str(a), "--title", "Export reports to CSV", "--body", "Part of epic")
        self.assertEqual(self.gh_state()["issues"][str(a)]["title"], "Export reports to CSV")
        self.tool("issue", "unlink", str(b))
        self.assertIsNone(json.loads(self.tool("issue", "view", str(b), "--json").stdout)["issue"]["parent"])

    def test_ship_merges_approves_deploy_and_closes(self):
        self.setup_board()
        n = json.loads(self.tool("issue", "create", "--stream", "bug", "--title", "Export broken", "--status", "UAT",
                                 "--json").stdout)["number"]
        st = self.gh_state()
        st["prs"] = {"5": {"title": f"#{n}: Fix export", "body": f"Refs #{n}", "headRefName": f"{n}-fix-export",
                           "isDraft": False, "state": "OPEN", "labels": [], "url": "https://pr/5", "headRefOid": "t1"},
                     "6": {"title": "Unrelated", "body": f"Refs #{n}", "headRefName": "other-thing", "isDraft": False,
                           "state": "OPEN", "labels": [{"name": "uat-passed"}], "url": "https://pr/6", "headRefOid": "o1"}}
        st["checks_pending"] = 1
        self.state.write_text(json.dumps(st))
        env = {**self.env, "HAAM_POLL_SECONDS": "0"}
        # Only with --human, and only after UAT passed
        self.assertNotEqual(self.tool("ship", str(n), env=env, check=False).returncode, 0)
        p = self.tool("ship", str(n), "--human", env=env, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("hasn't passed UAT", p.stdout + p.stderr)
        st = self.gh_state()
        st["prs"]["5"]["labels"] = [{"name": "uat-passed"}]
        self.state.write_text(json.dumps(st))
        # /release never merges
        p = self.tool("ship", str(n), "--human", "--merged-only", env=env, check=False)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(self.gh_state()["prs"]["5"]["state"], "OPEN")
        # The PR changed after the human tested it: refuse
        tested = self.proj / ".haam" / "tested.json"
        tested.parent.mkdir(exist_ok=True)
        tested.write_text(json.dumps({f"#{n}": "old"}))
        p = self.tool("ship", str(n), "--human", env=env, check=False)
        self.assertEqual(p.returncode, 1)
        self.assertIn("changed after the human tested it", p.stdout + p.stderr)
        tested.write_text(json.dumps({f"#{n}": "t1"}))
        # Not finished in time: exit 2 with a clear message, then a re-run finishes
        st = self.gh_state(); st["checks_pending"] = 1; self.state.write_text(json.dumps(st))
        p = self.tool("ship", str(n), "--human", "--wait", "0", env=env, check=False)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("Run the same command again", p.stdout)
        res = json.loads(self.tool("ship", str(n), "--human", "--json", env=env).stdout)
        self.assertEqual(res["state"], "live", res)
        self.assertEqual(self.gh_state()["prs"]["6"]["state"], "OPEN")   # only the issue's own PR
        st = self.gh_state()
        self.assertEqual(st["prs"]["5"]["state"], "MERGED")
        self.assertEqual(st["approved"]["state"], "approved")
        self.assertEqual(st["issues"][str(n)]["state"], "CLOSED")
        self.assertIn(f"repos/example-org/example-app/git/refs/heads/{n}-fix-export", st["deleted_refs"])
        self.assertEqual(json.loads(self.tool("issue", "view", str(n), "--json").stdout)["issue"]["status"], "Done")
        self.assertTrue(any("Released to production" in c["body"] for c in st["comments"]))
        # Running it again is harmless and doesn't post twice
        self.assertEqual(json.loads(self.tool("ship", str(n), "--human", "--json", env=env).stdout)["state"], "live")
        self.assertEqual(sum("Released to production" in c["body"] for c in self.gh_state()["comments"]), 1)

    def test_status_refuses_to_move_another_chats_claim(self):
        self.setup_board()
        n = json.loads(self.tool("issue", "create", "--stream", "bug", "--title", "Crash", "--status", "Ready",
                                 "--json").stdout)["number"]
        self.tool("issue", "claim", str(n))
        p = self.tool("issue", "status", str(n), "Ready", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("claimed", p.stderr)
        git(self.proj, "switch", "-q", "-c", f"{n}-crash")      # the chat working on it is on its branch
        self.tool("issue", "status", str(n), "In Review")
        git(self.proj, "switch", "-q", "main")
        self.tool("issue", "status", str(n), "Ready", "--force")
        # A batch: the second bug is claimed with the first one's branch
        m = json.loads(self.tool("issue", "create", "--stream", "bug", "--title", "Crash 2", "--status", "Ready",
                                 "--json").stdout)["number"]
        self.tool("issue", "claim", str(m), "--branch", f"{n}-crash")
        git(self.proj, "switch", "-q", f"{n}-crash")
        self.tool("issue", "status", str(m), "In Review")
        git(self.proj, "switch", "-q", "main")

    def test_handing_rework_over_again_clears_uat_failed_and_names_the_round(self):
        self.setup_board()
        n = json.loads(self.tool("issue", "create", "--stream", "bug", "--title", "Crash", "--status", "Ready",
                                 "--json").stdout)["number"]
        labels = lambda: self.gh_state()["issues"][str(n)]["labels"]  # noqa: E731
        # A first hand-over isn't rework: nothing to remove, no round
        res = json.loads(self.tool("issue", "status", str(n), "UAT", "--json").stdout)
        self.assertNotIn("rework_round", res)
        self.assertNotIn("rework", res["message"])
        for rnd in (1, 2):    # each failed test sends it back; each hand-over after it is the next round
            self.tool("issue", "comment", str(n), "--body", "❌ UAT failed\n- [ ] step 2: expected a total, saw 0")
            self.tool("issue", "label", str(n), "--add", "uat-failed")
            self.tool("issue", "status", str(n), "Ready")
            self.assertIn("uat-failed", labels())
            res = json.loads(self.tool("issue", "status", str(n), "UAT", "--json").stdout)
            self.assertEqual(res["rework_round"], rnd)
            self.assertIn(f"`🔁 Rework, round {rnd}`", res["message"])
            self.assertNotIn("uat-failed", labels())    # in UAT again: nothing reads it as "not fixed yet"
            self.assertEqual(json.loads(self.tool("issue", "view", str(n), "--json").stdout)["issue"]["status"], "UAT")

    def test_a_claim_from_a_chat_that_died_is_listed_and_released_only_when_the_owner_allows(self):
        self.setup_board()
        origin = self.tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        git(self.proj, "remote", "set-url", "origin", str(origin))
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "adopt HAAM")
        git(self.proj, "push", "-q", "-u", "origin", "main")
        new = lambda title: json.loads(self.tool("issue", "create", "--stream", "bug", "--title", title,  # noqa: E731
                                                 "--status", "Ready", "--json").stdout)["number"]
        n, fresh = new("Crash"), new("Typo")
        self.tool("issue", "claim", str(n), "--branch", f"{n}-crash")
        self.tool("issue", "claim", str(fresh))
        st = self.gh_state()
        ten_days_ago = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 10 * 86400))
        for c in st["comments"]:
            if c["issue"] == n:
                c["createdAt"] = ten_days_ago                  # the chat died ten days ago
        self.state.write_text(json.dumps(st))
        # Its branch got a commit an hour ago: still alive
        git(self.proj, "switch", "-q", "-c", f"{n}-crash")
        (self.proj / "fix.txt").write_text("wip\n")
        git(self.proj, "add", "fix.txt")
        subprocess.run(["git", "commit", "-qm", "wip"], cwd=self.proj, check=True, capture_output=True,
                       env={**self.env, "GIT_COMMITTER_DATE": time.strftime("%Y-%m-%dT%H:%M:%S",
                                                                           time.gmtime(time.time() - 3600)) + "Z"})
        git(self.proj, "push", "-q", "origin", f"{n}-crash")
        git(self.proj, "switch", "-q", "main")
        self.assertEqual(json.loads(self.tool("issue", "stale", "--json").stdout)["claims"], [])
        # The commit was old too: listed, quiet for ten days; the fresh claim isn't
        git(self.proj, "switch", "-q", f"{n}-crash")
        subprocess.run(["git", "commit", "-q", "--amend", "--no-edit"], cwd=self.proj, check=True,
                       env={**self.env, "GIT_COMMITTER_DATE": ten_days_ago})
        git(self.proj, "push", "-q", "-f", "origin", f"{n}-crash")
        git(self.proj, "switch", "-q", "main")
        listed = json.loads(self.tool("issue", "stale", "--json").stdout)
        self.assertEqual([c["number"] for c in listed["claims"]], [n])
        self.assertEqual(listed["claims"][0]["branches"], [f"{n}-crash"])
        self.assertFalse(listed["claims"][0]["releasable"])
        self.assertIn("tell the owner", self.tool("issue", "stale").stdout)
        # Off by default: an agent can't release it
        p = self.tool("issue", "release", str(n), "--stale", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("stale_claim_days is 0", p.stderr)
        # The owner allows it after 14 days: ten isn't enough
        self.tool("settings", "--set", "stale_claim_days=14", "--human")
        p = self.tool("issue", "release", str(n), "--stale", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("isn't quiet long enough", p.stderr)
        p = self.tool("issue", "release", str(fresh), "--stale", check=False)
        self.assertNotEqual(p.returncode, 0)
        # After 7 days: released, back to Ready, and the next chat is told where the work is
        self.tool("settings", "--set", "stale_claim_days=7", "--human")
        self.assertTrue(json.loads(self.tool("issue", "stale", "--json").stdout)["claims"][0]["releasable"])
        self.tool("issue", "release", str(n), "--stale")
        iss = json.loads(self.tool("issue", "view", str(n), "--json").stdout)["issue"]
        self.assertEqual(iss["status"], "Ready")
        self.assertEqual(iss["assignees"], [])
        last = [c["body"] for c in self.gh_state()["comments"] if c["issue"] == n][-1]
        self.assertTrue(last.startswith("🔓 Claim released"))
        self.assertIn(f"continues on branch `{n}-crash`", last)
        self.tool("settings", "--set", "stale_claim_days=0", "--human")          # 0 (off) is a valid value

    def test_metrics_measures_the_queues_reruns_defects_and_reverts(self):
        self.setup_board()
        st = self.gh_state()
        proj = st["projects"][0]
        status_f = next(f for f in proj["fields"] if f["name"] == "Status")
        done_o = next(o["id"] for o in status_f["options"] if o["name"] == "Done")
        base = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).replace(microsecond=0) - \
            __import__("datetime").timedelta(days=20)
        at = lambda days, hours=0: (base + __import__("datetime").timedelta(days=days, hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        iss = lambda n, title, labels, state="OPEN", **kw: {"id": f"I{n}", "title": title, "body": "", "state": state, "url": "u",
                                                           "labels": labels, "assignees": [], "created": at(0), **kw}
        st["issues"] = {
            # An idea: decided after 2 days, Ready a day later, built in a day, failed once, passed, shipped 12 hours later
            "1": iss(1, "Export CSV", ["stream:feature"], "CLOSED", closedAt=at(5, 12),
                     events=[{"label": "stream:idea", "at": at(0)}, {"label": "stream:feature", "at": at(2)},
                             {"label": "agent-ready", "at": at(3)}]),
            # A bug being built now: in the test queue, no verdict yet
            "2": iss(2, "Button misaligned", ["stream:bug"], created=at(6)),
            # A bug found after #1 shipped: a defect that got past the owner's test
            "3": iss(3, "Export loses the header row (#1)", ["stream:bug"], "CLOSED", created=at(8), closedAt=at(9)),
            # Epics are skipped
            "4": iss(4, "Epic: reporting", ["epic"]),
        }
        st["comments"] = [
            {"issue": 1, "body": "🤖 Claimed by @tester via Claude Code · branch `1-export-csv` · claim abc123", "createdAt": at(3, 2)},
            {"issue": 1, "body": "Plan: docs/uat/GH-1-export-csv.md. How to test: …", "createdAt": at(4)},
            {"issue": 1, "body": "❌ UAT failed by @tester: header missing", "createdAt": at(4, 6)},
            {"issue": 1, "body": "✅ UAT passed by @tester on 2026-10-05", "createdAt": at(5)},
            {"issue": 2, "body": "🤖 Claimed by @tester via Claude Code · branch `2-button` · claim def456", "createdAt": at(6, 1)},
            {"issue": 2, "body": "Plan: docs/uat/GH-2-button.md", "createdAt": at(6, 5)},
            {"issue": 3, "body": "⚖️ Decided from AGENTS.md §12: keep the header row", "createdAt": at(8, 1)},
        ]
        st["items"] = [{"id": "PVTI1", "project": proj["id"], "issue": 1, "values": {status_f["id"]: done_o}},
                       {"id": "PVTI3", "project": proj["id"], "issue": 3, "values": {status_f["id"]: done_o}}]
        self.state.write_text(json.dumps(st))
        git(self.proj, "commit", "-q", "--allow-empty", "-m", 'Revert "#7: slow query"')
        res = json.loads(self.tool("metrics", "--days", "60", "--json", "--save").stdout)
        self.assertEqual(res["issues"], 3)                                  # the epic isn't counted
        self.assertEqual(res["time_to_done_days"]["all"]["n"], 2)
        self.assertEqual(res["time_to_done_days"]["stream:bug"]["n"], 1)
        q = res["queues_hours"]
        self.assertEqual((q["decision"]["n"], q["decision"]["median"]), (1, 48.0))     # idea → approved
        self.assertEqual((q["spec"]["n"], q["spec"]["median"]), (1, 24.0))             # approved → Ready
        self.assertEqual((q["build"]["n"], q["build"]["median"]), (2, 14.0))            # Ready → UAT plan: 24 h and 4 h
        self.assertEqual(sorted(r["queues_h"].get("build") for r in res["rows"] if "build" in r["queues_h"]), [4.0, 24.0])
        self.assertEqual((q["test"]["n"], q["test"]["median"]), (1, 6.0))              # UAT plan → the owner's verdict
        self.assertEqual((q["ship"]["n"], q["ship"]["median"]), (1, 12.0))             # pass → Done
        self.assertEqual(res["reruns"], {"issues": 1, "failed_tests": 1, "issue_numbers": [1]})
        self.assertEqual((res["defects"]["found_in_uat"], res["defects"]["found_later"]), (1, 1))
        self.assertEqual(res["defects"]["later"], [{"bug": 3, "after": [1]}])
        self.assertEqual(res["reverts"]["count"], 1)
        self.assertEqual(res["judge"], {"decided": 1, "malformed": 0, "escalated": 0})
        self.assertTrue((self.proj / res["saved"]).exists())
        text = self.tool("metrics", "--days", "60").stdout
        self.assertIn("UAT plan → your verdict", text)
        self.assertIn("1 issue(s) came back from your test", text)

    def test_capacity_holds_new_work(self):
        self.setup_board()
        st = self.gh_state()
        st["prs"] = {str(k): {"title": f"PR {k}", "headRefName": f"b{k}", "state": "OPEN", "labels": [], "url": "u",
                              "isDraft": False} for k in range(1, 11)}
        self.state.write_text(json.dumps(st))
        res = json.loads(self.tool("capacity", "--json").stdout)
        self.assertTrue(res["hold"])
        self.assertEqual(res["open_prs"], 10)
        self.assertEqual(len(res["counted_prs"]), 10)                      # it says which PRs it counted
        self.assertIn("PR #3: PR 3", self.tool("capacity").stdout)
        self.tool("config", "--max-open-prs", "20", "--human")
        self.assertFalse(json.loads(self.tool("capacity", "--json").stdout)["hold"])

    def test_capacity_reads_limits_from_main_not_a_checked_out_branch(self):
        # Raised limits live on main; /test often leaves an older branch checked out in the main
        # folder. capacity must use main's limits, not that branch's working tree (comment on #3).
        self.setup_board()
        self.tool("config", "--max-open-prs", "50", "--max-in-uat", "30", "--human")
        git(self.proj, "add", "haam.config.json")
        git(self.proj, "commit", "-qm", "raise limits on main")
        st = self.gh_state()
        st["prs"] = {str(k): {"title": f"PR {k}", "headRefName": f"b{k}", "state": "OPEN", "labels": [], "url": "u",
                              "isDraft": False, "files": [{"path": f"src/f{k}.py"}]} for k in range(1, 16)}
        self.state.write_text(json.dumps(st))
        git(self.proj, "switch", "-qc", "old-limits")
        cfg = json.loads((self.proj / "haam.config.json").read_text())
        cfg["max_open_prs"], cfg["max_in_uat"] = 10, 10
        (self.proj / "haam.config.json").write_text(json.dumps(cfg, indent=2) + "\n")
        git(self.proj, "add", "haam.config.json")
        git(self.proj, "commit", "-qm", "old limits on branch")
        res = json.loads(self.tool("capacity", "--json").stdout)
        self.assertEqual((res["max_open_prs"], res["max_in_uat"]), (50, 30))
        self.assertFalse(res["hold"])
        git(self.proj, "switch", "-q", "main")

    def test_capacity_counts_ready_prs_and_the_uat_queue_with_a_batch_window(self):
        self.setup_board()
        st = self.gh_state()
        pr = lambda k, **kw: {"title": f"PR {k}", "headRefName": f"b{k}", "state": "OPEN", "labels": [], "url": "u",
                              "isDraft": False, "files": [{"path": f"src/f{k}.py"}], **kw}
        st["prs"] = {"1": pr(1), "2": pr(2, isDraft=True),
                     "3": pr(3, files=[{"path": "docs/specs/GH-3-x.md"}, {"path": "docs/epics/GH-3.md"}]),
                     "4": pr(4, isDraft=True, files=[{"path": "README.md"}])}
        self.state.write_text(json.dumps(st))
        self.tool("config", "--max-open-prs", "2", "--max-in-uat", "2", "--human")
        res = json.loads(self.tool("capacity", "--json").stdout)
        self.assertEqual(res["open_prs"], 1)                                # only the ready code PR counts
        self.assertEqual([p["number"] for p in res["draft_prs"]], [2])
        self.assertEqual(sorted(p["number"] for p in res["docs_prs"]), [3, 4])
        self.assertFalse(res["hold"])
        for t in ("A", "B"):
            self.tool("issue", "create", "--stream", "bug", "--title", t, "--status", "UAT")
        res = json.loads(self.tool("capacity", "--json").stdout)
        self.assertTrue(res["hold"])
        self.assertIn("2 changes waiting for the owner to test", res["reasons"][0])
        # A batch window raises the UAT limit until its last day, then the normal limit is back by itself
        future = str(__import__("datetime").date.today() + __import__("datetime").timedelta(days=3))
        self.assertNotEqual(self.tool("config", "--max-in-uat", "30", "--until", future, check=False).returncode, 0)
        self.tool("config", "--max-in-uat", "30", "--until", future, "--human")
        cfg = json.loads((self.proj / "haam.config.json").read_text())
        self.assertEqual(cfg["max_in_uat"], 2)                              # the normal limit stays as it is...
        self.assertNotIn("batch_window", cfg)
        win = self.proj / ".git" / "haam-settings-window.json"           # ...the raise is on this computer
        self.assertEqual(json.loads(win.read_text())["max_in_uat"]["value"], 30)
        res = json.loads(self.tool("capacity", "--json").stdout)
        self.assertEqual(res["max_in_uat"], 30)
        self.assertFalse(res["hold"])
        self.assertIn(f"Batch window until {future}", self.tool("capacity").stdout)
        w = json.loads(win.read_text())
        w["max_in_uat"]["until"] = "2020-01-01"
        win.write_text(json.dumps(w))
        self.assertTrue(json.loads(self.tool("capacity", "--json").stdout)["hold"])
        # An older batch window in haam.config.json still counts until its last day
        cfg["batch_window"] = {"until": future, "max_in_uat": 30}
        (self.proj / "haam.config.json").write_text(json.dumps(cfg))
        self.assertFalse(json.loads(self.tool("capacity", "--json").stdout)["hold"])
        cfg["batch_window"]["until"] = "2020-01-01"
        (self.proj / "haam.config.json").write_text(json.dumps(cfg))
        self.assertTrue(json.loads(self.tool("capacity", "--json").stdout)["hold"])
        self.assertNotEqual(self.tool("config", "--max-in-uat", "30", "--until", "2020-01-01", "--human",
                                      check=False).returncode, 0)        # not in the past
        self.tool("settings", "--set", "max_in_uat=12", "--until", future, "--human")
        self.assertEqual(json.loads(self.tool("capacity", "--json").stdout)["max_in_uat"], 12)
        self.tool("config", "--end-batch-window", "--human")
        self.assertNotIn("batch_window", json.loads((self.proj / "haam.config.json").read_text()))
        self.assertFalse(win.exists())
        self.assertTrue(json.loads(self.tool("capacity", "--json").stdout)["hold"])

    def test_settings_change_from_a_busy_main_folder_goes_in_a_pr(self):
        """The main folder has a test branch checked out with an unsaved change: the settings change is made in a
        temporary worktree of origin/main and opened as a PR, and the main folder's files stay as they were."""
        origin = self.tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        git(self.proj, "remote", "set-url", "origin", str(origin))
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "adopt HAAM")
        git(self.proj, "push", "-q", "-u", "origin", "main")
        git(self.proj, "switch", "-q", "-c", "12-test")                 # checkout-pr for a /test
        (self.proj / "README.md").write_text("# Example\nwork in progress\n")
        before = {"status": git_status(self.proj), "config": (self.proj / "haam.config.json").read_text()}
        res = json.loads(self.tool("settings", "--set", "max_in_uat=100", "--set", "review=local", "--human",
                                   "--json").stdout)
        pr = res["settings_pr"]
        self.assertTrue(pr["url"], pr)
        self.assertRegex(pr["branch"], r"^chore/haam-settings-\d{8}-\d{4}$")
        self.assertIn("12-test", pr["why"])
        # The main folder is untouched: same branch, same unsaved change, same settings file
        self.assertEqual(subprocess.run(["git", "branch", "--show-current"], cwd=self.proj, capture_output=True,
                                        text=True).stdout.strip(), "12-test")
        self.assertEqual(git_status(self.proj), before["status"])
        self.assertEqual((self.proj / "haam.config.json").read_text(), before["config"])
        # The branch on origin has the commit, made from main
        show = lambda *a: subprocess.run(["git", *a], cwd=origin, capture_output=True, text=True).stdout.strip()
        self.assertEqual(show("log", "-1", "--format=%s", pr["branch"]),
                         "chore: haam settings max_in_uat=100, review=local")
        self.assertEqual(show("rev-parse", f"{pr['branch']}~1"), show("rev-parse", "main"))
        cfg = json.loads(show("show", f"{pr['branch']}:haam.config.json"))
        self.assertEqual((cfg["max_in_uat"], cfg["review"]), (100, "local"))
        # ...and its PR says what changed
        made = [p for p in self.gh_state()["prs"].values() if p.get("headRefName") == pr["branch"]]
        self.assertEqual(len(made), 1)
        self.assertEqual(made[0]["title"], "chore: haam settings max_in_uat=100, review=local")
        self.assertIn("| `max_in_uat` | 10 | 100 |", made[0]["body"])
        # The temporary worktree and its local branch are gone
        wts = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=self.proj, capture_output=True,
                             text=True).stdout
        self.assertEqual(wts.count("worktree "), 1)
        self.assertEqual(subprocess.run(["git", "branch", "--list", "chore/*"], cwd=self.proj, capture_output=True,
                                        text=True).stdout.strip(), "")
        # Back on a clean main: today's behaviour, the change is written in the folder (and again with it unsaved)
        (self.proj / "README.md").write_text("# Example\n")
        git(self.proj, "switch", "-q", "main")
        for n in ("7", "8"):
            res = json.loads(self.tool("settings", "--set", f"max_in_uat={n}", "--human", "--json").stdout)
            self.assertIsNone(res["settings_pr"])
            self.assertEqual(json.loads((self.proj / "haam.config.json").read_text())["max_in_uat"], int(n))
        self.assertEqual(len([p for p in self.gh_state()["prs"].values()
                              if str(p.get("headRefName")).startswith("chore/")]), 1)

    def test_settings_recommend_sizes_the_limits(self):
        r = json.loads(self.tool("settings", "--recommend", "--builders", "2", "--chats", "3", "--testing-hours", "5",
                                 "--sittings", "5", "--json").stdout)
        self.assertEqual((r["max_in_uat"], r["max_open_prs"]), (10, 12))       # 60 min a sitting / 6 min a test
        self.assertEqual(r["agents_per_week"], 60)
        self.assertTrue(any("can produce about 60" in n for n in r["notes"]))  # more than 50 testable a week
        self.assertIn("--set max_in_uat=10 --set max_open_prs=12 --human", r["command"])
        r = json.loads(self.tool("settings", "--recommend", "--testing-hours", "2", "--sittings", "1",
                                 "--chats", "1", "--json").stdout)
        self.assertEqual(r["max_in_uat"], 20)
        self.assertTrue(any("batch window" in n for n in r["notes"]))
        r = json.loads(self.tool("settings", "--recommend", "--chats", "1", "--flow", "checks-first", "--json").stdout)
        self.assertEqual((r["max_in_uat"], r["max_open_prs"]), (10, 11))       # every waiting change is a ready PR
        for bad in (("--sittings", "0"), ("--minutes-per-test", "0"), ("--testing-hours", "-3"),
                    ("--testing-hours", "nan"), ("--testing-hours", "inf"), ("--builders", "0")):
            p = self.tool("settings", "--recommend", *bad, check=False)
            self.assertNotEqual(p.returncode, 0, bad)
            self.assertIn(bad[0], p.stderr)
        self.assertNotEqual(self.tool("settings", "--recommend", "--set", "max_in_uat=9", "--human",
                                      check=False).returncode, 0)
        before = (self.proj / "haam.config.json").read_text()
        self.assertIn("max_in_uat", self.tool("settings", "--recommend").stdout)   # no --human needed: changes nothing
        self.assertEqual((self.proj / "haam.config.json").read_text(), before)

    def test_agents_cant_mark_issues_themselves(self):
        self.setup_board()
        for lab in ("uat:skip", "agent-ready"):
            p = self.tool("issue", "create", "--stream", "bug", "--title", "x", "--label", lab, check=False)
            self.assertNotEqual(p.returncode, 0, lab)
            self.assertIn("decided", p.stdout + p.stderr)

    def test_issue_create_survives_the_boards_auto_add(self):
        self.setup_board()
        st = self.gh_state()
        st["auto_add_races"] = True
        self.state.write_text(json.dumps(st))
        res = json.loads(self.tool("issue", "create", "--stream", "bug", "--title", "Raced", "--status", "Ready",
                                   "--priority", "High", "--json", env={**self.env, "HAAM_POLL_SECONDS": "0"}).stdout)
        view = json.loads(self.tool("issue", "view", str(res["number"]), "--json").stdout)["issue"]
        self.assertEqual((view["status"], view["priority"]), ("Ready", "High"))

    def test_ship_carries_a_lane_change_waiting_to_deploy(self):
        self.setup_board()
        mk = lambda t, status: json.loads(self.tool("issue", "create", "--stream", "bug", "--title", t, "--status",
                                                    status, "--json").stdout)["number"]
        lane, a = mk("Bump deps", "Deploying"), mk("Fix A", "UAT")
        st = self.gh_state()
        st["prs"] = {"5": {"title": f"#{lane}: bump", "headRefName": f"{lane}-bump", "state": "MERGED",
                           "labels": [{"name": "uat:skip"}], "url": "https://pr/5", "mergeCommit": {"oid": "merge5"}},
                     "6": {"title": f"#{a}: fix", "headRefName": f"{a}-fix", "state": "OPEN", "isDraft": False,
                           "labels": [{"name": "uat-passed"}], "url": "https://pr/6"}}
        st["runs"] = [{"databaseId": 3, "status": "waiting", "conclusion": "", "url": "https://run/3", "headSha": "merge5"}]
        self.state.write_text(json.dumps(st))
        env = {**self.env, "HAAM_POLL_SECONDS": "0"}
        res = json.loads(self.tool("ship", str(a), "--human", "--json", env=env).stdout)
        self.assertEqual(res["state"], "live", res)
        st = self.gh_state()
        self.assertEqual(st["cancelled"], ["3"])                     # the lane's waiting run: the new one includes it
        self.assertEqual(len(st["approvals"]), 1)
        self.assertEqual(st["issues"][str(lane)]["state"], "CLOSED")   # it went out in the same deploy

    def test_ship_several_with_one_deploy(self):
        self.setup_board()
        mk = lambda t: json.loads(self.tool("issue", "create", "--stream", "bug", "--title", t, "--status", "UAT",
                                            "--json").stdout)["number"]
        a, b, c = mk("Fix A"), mk("Fix B"), mk("Bump deps")
        st = self.gh_state()
        pr = lambda n, labels: {"title": f"#{n}: x", "body": f"Refs #{n}", "headRefName": f"{n}-x", "isDraft": False,
                                "state": "OPEN", "labels": [{"name": l} for l in labels], "url": f"https://pr/{n}"}
        st["prs"] = {"5": pr(a, ["uat-passed"]), "6": pr(b, ["uat-passed"]), "7": pr(c, ["uat:skip"]),
                     "8": {**pr(99, []), "title": "Untested"}}
        self.state.write_text(json.dumps(st))
        env = {**self.env, "HAAM_POLL_SECONDS": "0"}
        res = json.loads(self.tool("ship", "--all", "--human", "--json", env=env).stdout)
        self.assertEqual(res["state"], "live", res)
        self.assertEqual(sorted(res["merged"]), sorted([f"#{a}", f"#{b}", f"#{c}"]))   # passed + the no-UAT lane
        st = self.gh_state()
        self.assertEqual(st["prs"]["8"]["state"], "OPEN")                              # untested stays
        self.assertEqual(len(st["approvals"]), 1)                                      # one deploy for all three
        self.assertEqual(len(st["cancelled"]), 2)                                      # the older runs
        for n in (a, b, c):
            self.assertEqual(st["issues"][str(n)]["state"], "CLOSED")
        # A lane PR is refused by plain ship while it's labelled human-review (protected areas)
        st["prs"]["9"] = pr(77, ["uat:skip", "human-review"])
        self.state.write_text(json.dumps(st))
        p = self.tool("ship", "77", "--human", env=env, check=False)
        self.assertIn("hasn't passed UAT", p.stdout + p.stderr)

    def test_manual_deploy_and_batch_pr(self):
        self.setup_board()
        self.tool("config", "--deploy", "manual", "--human")
        mk = lambda t: json.loads(self.tool("issue", "create", "--stream", "bug", "--title", t, "--status", "UAT",
                                            "--json").stdout)["number"]
        a, b = mk("Export crash"), mk("Export button")
        st = self.gh_state()
        st["prs"] = {"5": {"title": f"#{a} #{b}: Fix export bugs (epic #9)", "body": "", "headRefName": f"{a}-export-bugs",
                           "isDraft": False, "state": "OPEN", "labels": [{"name": "uat-passed"}], "url": "https://pr/5",
                           "headRefOid": "t1"}}
        self.state.write_text(json.dumps(st))
        env = {**self.env, "HAAM_POLL_SECONDS": "0"}
        p = self.tool("ship", str(b), "--human", env=env, check=False)       # found through the batch title
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)                # waiting for the human, not "run again"
        self.assertIn("deploys by hand", p.stdout)
        self.assertEqual(self.gh_state()["prs"]["5"]["state"], "MERGED")
        self.assertEqual(self.gh_state()["issues"][str(a)]["state"], "OPEN")
        self.tool("ship", str(b), "--human", "--live", env=env)
        st = self.gh_state()
        self.assertEqual((st["issues"][str(a)]["state"], st["issues"][str(b)]["state"]), ("CLOSED", "CLOSED"))
        self.assertNotIn("approved", st)                                     # nothing to approve on manual deploys

    def test_ci_usage_adds_up_minutes(self):
        self.setup_board()
        st = self.gh_state()
        st["runs_api"] = [
            {"id": 1, "name": "Review", "event": "pull_request", "created_at": "2026-10-17T10:00:00Z", "pull_requests": [{"number": 5}]},
            {"id": 2, "name": "CI", "event": "pull_request", "created_at": "2026-10-17T11:00:00Z", "pull_requests": [{"number": 5}]},
            {"id": 3, "name": "CI", "event": "schedule", "created_at": "2026-10-18T03:00:00Z", "pull_requests": []}]
        job = lambda name, a, b, labels=("ubuntu-24.04",), concl="success": {
            "name": name, "started_at": a, "completed_at": b, "labels": list(labels), "conclusion": concl}
        st["jobs_api"] = {
            "1": [job("ai review runner", "2026-10-17T10:00:00Z", "2026-10-17T10:09:10Z"),     # 10 min (rounded up)
                  job("review scope", "2026-10-17T10:00:00Z", "2026-10-17T10:00:05Z")],        # 1
            "2": [job("ci", "2026-10-17T11:00:00Z", "2026-10-17T11:02:00Z", ("macos-15",)),       # 2 x 10
                  job("skipped", "2026-10-17T11:00:00Z", "2026-10-17T11:05:00Z", concl="skipped")],
            "3": [job("ci", "2026-10-18T03:00:00Z", "2026-10-18T03:30:00Z", ("self-hosted",))]}   # not billed
        self.state.write_text(json.dumps(st))
        res = json.loads(self.tool("ci-usage", "--json").stdout)
        self.assertEqual(res["billable_minutes"], 31)
        self.assertEqual(res["by_workflow"], {"CI": 20, "Review": 11})
        self.assertEqual(res["own_runner_minutes"], 30)
        self.assertEqual(res["pull_requests"], 1)

    def test_settings_keep_an_existing_own_runner(self):
        self.setup_board()
        st = self.gh_state()
        st["variables"] = {"HAAM_RUNNER": "my-mac"}
        self.state.write_text(json.dumps(st))
        cfg_file = self.proj / "haam.config.json"
        cfg = json.loads(cfg_file.read_text())
        cfg.pop("runner", None)
        cfg_file.write_text(json.dumps(cfg))
        self.tool("settings", "--set", "nightly=off", "--apply", "--human")
        self.assertEqual(self.gh_state()["variables"], {"HAAM_RUNNER": "my-mac", "HAAM_NIGHTLY": "off"})
        cfg = json.loads(cfg_file.read_text())
        self.assertEqual((cfg["runner"], cfg["runner_label"]), ("self-hosted", "my-mac"))

    def test_ci_settings_and_local_review(self):
        self.setup_board()
        self.tool("ci-settings", "--review", "local", "--runner", "self-hosted", "--human")             # plan only
        self.assertEqual(self.gh_state().get("variables", {}), {})
        self.tool("ci-settings", "--review", "local", "--runner", "self-hosted", "--apply", "--human")
        self.assertEqual(self.gh_state()["variables"], {"HAAM_REVIEW": "local"})     # no own runner on a public repo
        self.env = {**self.env, "FAKE_GH_PRIVATE": "1"}
        self.tool("ci-settings", "--runner", "self-hosted", "--apply", "--human")
        self.assertEqual(self.gh_state()["variables"], {"HAAM_REVIEW": "local", "HAAM_RUNNER": "self-hosted"})
        self.tool("ci-settings", "--runner", "github", "--apply", "--human")
        self.assertEqual(self.gh_state()["variables"], {"HAAM_REVIEW": "local"})
        # A fake reviewer agent: approves the code, finds nothing in security
        bin_dir = self.tmp / "bin"
        (bin_dir / "claude").write_text("#!/bin/sh\ncase \"$2\" in *'for security only'*) echo 'SECURITY_FINDINGS: 0';; "
                                        "*) printf 'Looks fine.\\nVERDICT: APPROVE\\n';; esac\n")
        (bin_dir / "claude").chmod(0o755)
        origin = self.tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        git(self.proj, "remote", "set-url", "origin", str(origin))
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "kit")
        git(self.proj, "push", "-q", "origin", "main")
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.proj, capture_output=True, text=True).stdout.strip()
        st = self.gh_state()
        st["prs"] = {"5": {"title": "#12: Fix", "body": "Refs #12", "headRefName": "12-fix", "state": "OPEN", "labels": [],
                           "url": "u", "isDraft": False, "headRefOid": head}}
        self.state.write_text(json.dumps(st))
        res = json.loads(self.tool("review", "12", "--json").stdout)
        self.assertEqual(res["results"], {"ai-review": "success", "security-review": "success"})
        final = {s["context"]: s["state"] for s in self.gh_state()["statuses"]}
        self.assertEqual(final, {"ai-review": "success", "security-review": "success"})
        self.assertFalse((self.proj / ".claude/worktrees/review-pr-5").exists())     # the clean checkout is removed
        # Protected areas are reviewed on GitHub
        st = self.gh_state(); st["prs"]["5"]["labels"] = [{"name": "human-review"}]; self.state.write_text(json.dumps(st))
        p = self.tool("review", "12", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("protected area", p.stderr)

    def test_triage_reject_closes_as_not_planned_and_needs_human(self):
        self.setup_board()
        n = json.loads(self.tool("issue", "create", "--stream", "idea", "--title", "Dark mode", "--json").stdout)["number"]
        self.assertNotEqual(self.tool("issue", "status", str(n), "Canceled", check=False).returncode, 0)
        self.assertEqual(self.gh_state()["issues"][str(n)]["state"], "OPEN")
        # HAAM_POLL_SECONDS=0: no wait; Canceled is still re-applied after close so a board
        # "Item closed → Done" workflow can't leave the card as Done (#4).
        out = self.tool("issue", "status", str(n), "Canceled", "--human",
                        env={**self.env, "HAAM_POLL_SECONDS": "0"}).stdout
        self.assertEqual(self.gh_state()["issues"][str(n)]["state"], "CLOSED")
        self.assertIn("Canceled re-applied after close", out)
        self.assertEqual(json.loads(self.tool("issue", "view", str(n), "--json").stdout)["issue"]["status"],
                         "Canceled")
        m = json.loads(self.tool("issue", "create", "--stream", "idea", "--title", "Later", "--json").stdout)["number"]
        self.tool("issue", "status", str(m), "Parked", "--human")
        self.assertEqual(self.gh_state()["issues"][str(m)]["state"], "OPEN")
        self.tool("issue", "status", str(m), "Discovery")

    def test_feature_starts_in_backlog_and_bug_priority(self):
        self.setup_board()
        f = json.loads(self.tool("issue", "create", "--stream", "feature", "--title", "Slice 1", "--json").stdout)
        b = json.loads(self.tool("issue", "create", "--stream", "bug", "--title", "Crash", "--priority", "Urgent", "--json").stdout)
        self.assertEqual(f["status"], "Backlog")
        bug = json.loads(self.tool("issue", "view", str(b["number"]), "--json").stdout)["issue"]
        self.assertEqual((bug["status"], bug["priority"]), ("Triage", "Urgent"))

    def test_pr_sync_moves_linked_issues(self):
        self.setup_board()
        n = json.loads(self.tool("issue", "create", "--stream", "feature", "--title", "X", "--status", "In Progress", "--json").stdout)["number"]
        st = self.gh_state()
        st["prs"] = {"5": {"title": f"#{n}: Do X", "body": f"Refs #{n}", "headRefName": f"{n}-do-x", "isDraft": False},
                     "6": {"title": "Draft", "body": f"Refs #{n}", "headRefName": "x", "isDraft": True}}
        self.state.write_text(json.dumps(st))
        self.tool("sync-pr", "--pr", "6", "--event", "opened")
        self.assertEqual(json.loads(self.tool("issue", "view", str(n), "--json").stdout)["issue"]["status"], "In Progress")
        self.tool("sync-pr", "--pr", "5", "--event", "opened")
        self.assertEqual(json.loads(self.tool("issue", "view", str(n), "--json").stdout)["issue"]["status"], "In Review")
        self.tool("issue", "status", str(n), "UAT")
        self.tool("sync-pr", "--pr", "5", "--event", "opened")  # reopen must not move it back
        self.assertEqual(json.loads(self.tool("issue", "view", str(n), "--json").stdout)["issue"]["status"], "UAT")
        self.tool("sync-pr", "--pr", "5", "--event", "merged")
        self.assertEqual(json.loads(self.tool("issue", "view", str(n), "--json").stdout)["issue"]["status"], "Deploying")

    def test_pr_sync_leaves_epics_mentions_docs_and_spikes_alone(self):
        self.setup_board()
        mk = lambda *a: json.loads(self.tool("issue", "create", *a, "--json").stdout)["number"]
        epic = mk("--stream", "feature", "--epic", "--title", "Reporting", "--status", "In Progress")
        a = mk("--stream", "feature", "--title", "Slice A", "--status", "In Progress", "--parent", str(epic))
        b = mk("--stream", "feature", "--title", "Slice B", "--status", "Backlog", "--parent", str(epic))
        ctx = mk("--stream", "feature", "--title", "Related", "--status", "Ready")
        st = self.gh_state()
        code = [{"path": "src/report.py"}]
        st["prs"] = {
            "5": {"title": f"#{a}: Slice A (epic #{epic})", "body": f"Refs #{a}\nRefs #{epic}\nSee also refs #{ctx}",
                  "headRefName": f"{a}-slice-a", "isDraft": False, "files": code},
            "6": {"title": f"#{epic}: Brief", "body": f"Refs #{epic}\nRefs #{b}", "headRefName": f"docs/{epic}-epic",
                  "isDraft": False, "files": [{"path": "docs/epics/GH-1-reporting.md"}]},
            "7": {"title": f"#{b}: Prototype", "body": f"Refs #{b}", "headRefName": f"spike/{b}-try", "isDraft": False,
                  "files": code}}
        self.state.write_text(json.dumps(st))
        status = lambda n: json.loads(self.tool("issue", "view", str(n), "--json").stdout)["issue"]["status"]
        out = self.tool("sync-pr", "--pr", "5", "--event", "opened").stdout
        self.assertEqual((status(a), status(epic), status(ctx)), ("In Review", "In Progress", "Ready"))
        self.assertIn("an epic", out)
        self.tool("sync-pr", "--pr", "5", "--event", "merged")
        self.assertEqual((status(a), status(epic), status(ctx)), ("Deploying", "In Progress", "Ready"))
        for pr_ in ("6", "7"):                                              # docs-only, and a spike
            for ev in ("opened", "merged"):
                self.tool("sync-pr", "--pr", pr_, "--event", ev)
        self.assertEqual((status(epic), status(b)), ("In Progress", "Backlog"))

    def test_issue_command_refuses_on_linear_projects(self):
        self.tool("config", "--tracker", "linear")
        p = self.tool("issue", "list", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("Linear", p.stdout + p.stderr)


class TestLinkedIssues(unittest.TestCase):
    def test_parsing(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("haam_mod", TOOL)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        f = mod.linked_issue_numbers
        self.assertEqual(f({"title": "#12: Add x", "body": "", "headRefName": "feature"}), [12])
        self.assertEqual(f({"title": "Add x", "body": "Refs #7\nalso fixes #9", "headRefName": "x"}), [7, 9])
        self.assertEqual(f({"title": "Add x", "body": "", "headRefName": "33-add-x"}), [33])
        self.assertEqual(f({"title": "Bump #2 deps", "body": "see issue #4", "headRefName": "dependabot/x"}), [])
        pat = mod.branch_pattern
        self.assertTrue(pat(12).search("12-fix"))
        self.assertFalse(pat(12).search("120-other"))
        self.assertFalse(pat(12).search("spike/12-try"))
        self.assertTrue(pat("APP-12").search("app-12-fix"))
        self.assertTrue(pat("APP-12").search("jorge/app-12-fix"))
        self.assertFalse(pat("APP-12").search("spike/app-12-try"))
        self.assertFalse(pat("APP-12").search("app-120-fix"))
        self.assertEqual(mod.branch_issue("jorge/app-12-fix", "APP-1"), "APP-12")
        self.assertEqual(mod.branch_issue("12-epic-x", 13), 12)
        self.assertIsNone(mod.branch_issue("spike/12-x", 13))


class TestPlanCases(unittest.TestCase):
    """The plan's `Where` column, as the agents' lane reads it."""

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("haam_mod", TOOL)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)

    def test_the_kits_own_template_gives_an_agent_nothing_until_a_builder_says_so(self):
        template = TOOL.parents[2] / "docs" / "templates" / "uat-plan.md"
        files = [template] + sorted((TOOL.parents[2] / "i18n").glob("*/docs/templates/uat-plan.md"))
        self.assertEqual(len(files), 7)
        for f in files:                                    # every language keeps the column the tool looks for
            cases = self.mod.plan_cases(f.read_text())
            self.assertEqual([(c["n"], c["where"]) for c in cases], [("1", ""), ("2", ""), ("3", ""), ("4", "")], f)

    def test_where_each_case_can_be_shown(self):
        f = self.mod.plan_cases
        self.assertIsNone(f("# Plan\n\n| # | AC | Steps | Pass? |\n|---|---|---|---|\n| 1 | AC1 | do | [ ] |\n"))
        text = ("## Test cases\n<!-- note -->\n| # | AC | Steps | Expected | **Where** | Pass? |\n|--|--|--|--|:--|--|\n"
                "| 1 | AC1 | a \\| b | c | `test` | [ ] |\n| 2a | AC2 | x | y | Simulator: API 35 image | [ ] |\n"
                "| 3 | AC3 | x | y | device (a chip read) | [ ] |\n| 4 | AC4 | x | y | person | [ ] |\n"
                "| 5 | AC5 | x | y | testing by hand | [ ] |\n| 6 | AC6 | x | y | | [ ] |\n\n| 9 | another table | test |\n")
        self.assertEqual([(c["n"], c["where"], c["note"]) for c in f(text)],
                         [("1", "test", ""), ("2a", "simulator", "api 35 image"), ("3", "device", "a chip read"),
                          ("4", "person", ""), ("5", "", "testing by hand"), ("6", "", "")])
        self.assertEqual(self.mod.say_cases(f(text)[:2]), "cases 1, 2a")
        self.assertEqual(self.mod.say_cases(f(text)[2:5], True),
                         "cases 3 (device: a chip read), 4 (person), 5 (the plan doesn't say where)")


class TestHelpers(unittest.TestCase):
    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("haam_mod", TOOL)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)

    def test_release_order_is_by_issue_number_as_a_number(self):
        """#852 before #1879 (as text, "#1879" sorts first); --first goes before everything, in the order given."""
        items = [("#1879", {"issues": ["#1879"]}), ("#852", {"issues": ["#852"]}), ("#90", {"issues": ["#1200", "#90"]}),
                 ("APP-7", {"issues": ["APP-7"]})]
        self.assertEqual([k for k, _ in self.mod.release_order(items)], ["APP-7", "#90", "#852", "#1879"])
        self.assertEqual([k for k, _ in self.mod.release_order(items, ["#1879", "#852"])],
                         ["#1879", "#852", "APP-7", "#90"])

    def test_required_fields_for(self):
        cfg = {"required_issue_fields": ["Area", "Kind", "Code check"]}
        self.assertEqual(self.mod.required_fields_for(cfg), ["Area", "Kind", "Code check"])
        self.assertEqual(self.mod.required_fields_for(cfg, epic=True), ["Area", "Kind"])
        cfg["required_epic_fields"] = ["Area"]
        self.assertEqual(self.mod.required_fields_for(cfg, epic=True), ["Area"])
        cfg["required_epic_fields"] = []
        self.assertEqual(self.mod.required_fields_for(cfg, epic=True), [])

    def test_merge_ruleset_drops_obsolete_haam_checks(self):
        wanted = self.mod.ruleset_body({"ci": "off", "backup_approvers_github": []})
        current = {
            "name": "HAAM main protection", "target": "branch", "enforcement": "active",
            "conditions": wanted["conditions"], "bypass_actors": [],
            "rules": [
                {"type": "deletion"},
                {"type": "non_fast_forward"},
                {"type": "pull_request", "parameters": wanted["rules"][2]["parameters"]},
                {"type": "required_status_checks", "parameters": {
                    "strict_required_status_checks_policy": False,
                    "required_status_checks": [{"context": c} for c in
                                              ["ci", "secrets", "dependencies", "ai-review", "security-review",
                                               "release-gate", "project-lint"]]}},
            ],
        }
        body, changes, _ = self.mod.merge_ruleset(current, wanted)
        checks = next(r for r in body["rules"] if r["type"] == "required_status_checks")
        ctx = [c["context"] for c in checks["parameters"]["required_status_checks"]]
        self.assertNotIn("ci", ctx)
        self.assertIn("secrets", ctx)
        self.assertIn("project-lint", ctx)  # project's own check kept
        self.assertTrue(any("Stop requiring" in c and "ci" in c for c in changes))

    def test_project_patch_named_and_leftover(self):
        kit = (b"# Skill\n\nKit body.\n\n<!-- HAAM:project-patch:deploy -->\n"
               b"<!-- /HAAM:project-patch:deploy -->\n")
        cur = (b"# Skill\n\nOld body.\n\n<!-- HAAM:project-patch:deploy -->\nDeploy: use fly.\n"
               b"<!-- /HAAM:project-patch:deploy -->\n\n<!-- HAAM:project-patch -->\nExtra note.\n"
               b"<!-- /HAAM:project-patch -->\n")
        patches = self.mod.extract_project_patches(cur)
        self.assertEqual([(n.decode() if n else None, b.decode()) for n, b in patches],
                         [("deploy", "Deploy: use fly."), (None, "Extra note.")])
        out = self.mod.apply_project_patches(kit, patches).decode()
        self.assertIn("Deploy: use fly.", out)
        self.assertIn("Extra note.", out)
        self.assertIn("Project additions", out)
        self.assertIn("Kit body.", out)


class TestWorktrees(ToolTestCase):
    def setUp(self):
        super().setUp()
        self.origin = self.tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        git(self.proj, "remote", "set-url", "origin", str(self.origin))
        self.install()
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "adopt HAAM")
        git(self.proj, "push", "-q", "-u", "origin", "main")
        (self.proj / ".env").write_text("APP_MODE=local\n")

    def wt(self, *args, cwd=None, check=True):
        return self.run_tool("worktree", *args, tool=self.installed_tool(), cwd=cwd, check=check)

    def test_new_copies_local_files_and_status_knows_where_it_is(self):
        res = json.loads(self.wt("new", "w1", "--json").stdout)
        w1 = Path(res["path"])
        self.assertEqual(w1, (self.proj / ".claude/worktrees/w1").resolve())
        self.assertEqual(res["copied"], [".env"])
        self.assertEqual((w1 / ".env").read_text(), "APP_MODE=local\n")
        self.assertTrue((w1 / "AGENTS.md").exists())
        self.assertNotIn(".claude/worktrees", git_status(self.proj))
        self.assertTrue(json.loads(self.wt("status", "--json", cwd=w1).stdout)["in_worktree"])
        self.assertFalse(json.loads(self.wt("status", "--json").stdout)["in_worktree"])
        (w1 / ".env").unlink()
        self.assertEqual(json.loads(self.wt("prep", "--json", cwd=w1).stdout)["copied"], [".env"])
        self.assertEqual(json.loads(self.wt("prep", "--json", cwd=w1).stdout)["copied"], [])
        self.assertNotEqual(self.wt("new", "w1", check=False).returncode, 0)

    def test_custom_worktree_dir(self):
        area = self.tmp / "agent-wt"
        self.run_tool("config", "--worktree-dir", str(area), "--human", tool=self.installed_tool())
        res = json.loads(self.wt("new", "w1", "--json").stdout)
        w1 = Path(res["path"])
        self.assertEqual(w1, (area / "w1").resolve())
        st = json.loads(self.wt("status", "--json", cwd=w1).stdout)
        self.assertTrue(st["in_worktree"])
        self.assertEqual(Path(st["worktree_path"]).resolve(), area.resolve())
        listed = json.loads(self.wt("list", "--json").stdout)
        self.assertIn(w1, [Path(w["path"]).resolve() for w in listed])

    def test_tracked_files_are_never_copied(self):
        (self.proj / ".worktreeinclude").write_text("README.md\n.env\n")
        res = json.loads(self.wt("new", "w2", "--json").stdout)
        self.assertEqual(res["copied"], [".env"])
        self.assertTrue(any("README.md" in s for s in res["skipped"]))

    def test_clean_removes_only_finished_worktrees(self):
        done = Path(json.loads(self.wt("new", "done", "--json").stdout)["path"])
        git(done, "switch", "-q", "-c", "5-fix")
        (done / "fix.txt").write_text("fixed\n")
        git(done, "add", "fix.txt")
        git(done, "commit", "-qm", "#5: fix")
        git(done, "push", "-q", "-u", "origin", "5-fix")
        git(self.origin, "branch", "-D", "5-fix")                         # PR merged, GitHub deleted the branch
        busy = Path(json.loads(self.wt("new", "busy", "--json").stdout)["path"])
        (busy / "wip.txt").write_text("not saved\n")
        fresh = Path(json.loads(self.wt("new", "fresh", "--json").stdout)["path"])
        git(fresh, "switch", "-q", "-c", "6-start")                       # agent just started, nothing pushed
        plan = json.loads(self.wt("clean", "--json").stdout)
        items = {i["text"]: i["detail"] for s in plan["sections"] for i in s["items"]}
        self.assertIn(f"remove: {done}", items)
        self.assertIn(f"keep: {busy}", items)
        self.assertIn(f"keep: {fresh}", items)
        self.assertTrue(done.exists())                                      # plan only
        self.wt("clean", "--apply")
        self.assertFalse(done.exists())
        self.assertTrue(busy.exists() and fresh.exists())

    def age(self, wt, days=3):
        """Make a worktree look untouched for `days` (its index is what clean reads as last use)."""
        idx = Path(subprocess.run(["git", "rev-parse", "--absolute-git-dir"], cwd=wt, capture_output=True,
                                  text=True).stdout.strip()) / "index"
        old = time.time() - days * 86400
        os.utime(idx, (old, old))

    def clean_items(self, *args, env=None):
        plan = json.loads(self.run_tool("worktree", "clean", "--json", *args, tool=self.installed_tool(),
                                        env=env).stdout)
        def key(text):          # "remove: <path>" with the path resolved (temp folders sit behind a symlink)
            verb, _, path = text.partition(": ")
            return f"{verb}: {Path(path).resolve()}" if path.startswith("/") else text
        return {key(i["text"]): i["detail"] for s in plan["sections"] for i in s["items"]}

    def fake_gh_merged(self, prs):
        """A `gh` that only answers `pr list --state merged` (with `prs`); anything else fails."""
        bin_dir = self.tmp / "bin-merged"
        bin_dir.mkdir(exist_ok=True)
        (self.tmp / "merged.json").write_text(json.dumps(prs))
        gh = bin_dir / "gh"
        gh.write_text(f"#!{sys.executable}\nimport sys\n"
                      "if sys.argv[1:3] == ['pr', 'list'] and 'merged' in sys.argv:\n"
                      f"    print(open({str(self.tmp / 'merged.json')!r}).read()); sys.exit(0)\n"
                      "sys.exit(1)\n")
        gh.chmod(0o755)
        return {**self.env, "PATH": f"{bin_dir}{os.pathsep}{self.env['PATH']}"}

    def test_clean_removes_a_worktree_shipped_in_a_release_pr(self):
        """grouping: release: the issue branch stays on origin and has no PR of its own; its commit reached main
        through a squash-merged release PR whose branch is gone (GitHub keeps it as pull/<n>/head)."""
        shipped = Path(json.loads(self.wt("new", "shipped", "--json").stdout)["path"])
        git(shipped, "switch", "-q", "-c", "7-export")
        (shipped / "export.txt").write_text("export\n")
        git(shipped, "add", "export.txt")
        git(shipped, "commit", "-qm", "#7: export")
        git(shipped, "push", "-q", "-u", "origin", "7-export")
        tip = subprocess.run(["git", "rev-parse", "HEAD"], cwd=shipped, capture_output=True, text=True).stdout.strip()
        open_ = Path(json.loads(self.wt("new", "open", "--json").stdout)["path"])   # pushed, not shipped
        git(open_, "switch", "-q", "-c", "8-import")
        (open_ / "import.txt").write_text("import\n")
        git(open_, "add", "import.txt")
        git(open_, "commit", "-qm", "#8: import")
        git(open_, "push", "-q", "-u", "origin", "8-import")
        # ship --all, done elsewhere: a release branch merges 7-export, the PR squash-merges, the branch is deleted
        other = self.tmp / "other"
        subprocess.run(["git", "clone", "-q", str(self.origin), str(other)], check=True)
        git(other, "config", "user.email", "test@example.com")
        git(other, "config", "user.name", "Test")
        git(other, "switch", "-q", "-c", "release/1")
        git(other, "merge", "-q", "--no-ff", "-m", "#7: export", "origin/7-export")
        (other / "release-note.txt").write_text("only on the release branch\n")      # an object the main folder lacks
        git(other, "add", "-A")
        git(other, "commit", "-qm", "release note")
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=other, capture_output=True, text=True).stdout.strip()
        git(other, "push", "-q", "origin", f"{head}:refs/pull/9/head")
        git(other, "switch", "-q", "main")
        git(other, "merge", "-q", "--squash", "release/1")
        git(other, "commit", "-qm", "Release (#9)")
        git(other, "push", "-q", "origin", "main")
        self.assertNotEqual(subprocess.run(["git", "cat-file", "-e", head], cwd=self.proj).returncode, 0)
        env = self.fake_gh_merged([{"number": 9, "headRefOid": head, "mergedAt": "2026-11-01T10:00:00Z"}])

        items = self.clean_items(env=env)
        self.assertIn("its work is in PR #9 (shipped); removed once unused for 24h",
                      items[f"keep: {shipped.resolve()}"])
        self.assertIn("still on origin", items[f"keep: {open_.resolve()}"])
        self.age(shipped)
        self.age(open_)
        items = self.clean_items(env=env)                       # aged once: clean's own git status keeps that age
        self.assertIn(f"remove: {shipped.resolve()}", items)
        self.assertIn("still on origin", items[f"keep: {open_.resolve()}"])    # its work isn't anywhere yet
        self.run_tool("worktree", "clean", "--apply", tool=self.installed_tool(), env=env)
        self.assertFalse(shipped.exists())
        self.assertTrue(open_.exists())
        self.assertIn(tip, subprocess.run(["git", "rev-list", head], cwd=self.proj, capture_output=True,
                                          text=True).stdout)                    # fetched as pull/9/head

    def test_clean_removes_a_pushed_worktree_whose_commit_is_in_main(self):
        """Merged with a merge commit (or fast-forward) while its branch stays on origin: its work is in main."""
        wt = Path(json.loads(self.wt("new", "ff", "--json").stdout)["path"])
        git(wt, "switch", "-q", "-c", "10-docs")
        (wt / "docs.txt").write_text("docs\n")
        git(wt, "add", "docs.txt")
        git(wt, "commit", "-qm", "#10: docs")
        git(wt, "push", "-q", "-u", "origin", "10-docs")
        git(wt, "push", "-q", "origin", "HEAD:main")
        self.age(wt)
        env = self.fake_gh_merged([])
        self.assertIn(f"remove: {wt.resolve()}", self.clean_items(env=env))

    def test_clean_covers_claude_code_folder_and_old_folders_on_request(self):
        self.run_tool("config", "--worktree-dir", "../agent-wt", "--human", tool=self.installed_tool())
        native = self.proj / ".claude/worktrees/native"          # Claude Code's own, whatever worktree_dir says
        old = self.tmp / "old-wt" / "w1"                         # an older project rule's sibling folder
        for w in (native, old):
            git(self.proj, "worktree", "add", "-q", "--detach", str(w))
            self.age(w)
        items = self.clean_items()
        self.assertIn(f"remove: {native.resolve()}", items)
        self.assertIn("--also", items[f"keep: {old.resolve()}"])
        doctor = self.run_tool("doctor", tool=self.installed_tool(), check=False).stdout
        self.assertIn("1 worktree(s) outside ../agent-wt", doctor)
        self.assertIn("--also", doctor)
        self.assertIn(f"remove: {old.resolve()}", self.clean_items("--also", str(self.tmp / "old-wt")))
        self.run_tool("worktree", "clean", "--apply", "--also", str(self.tmp / "old-wt"), tool=self.installed_tool())
        self.assertFalse(old.exists())
        self.assertFalse(native.exists())

    def test_clean_keeps_a_worktree_a_program_is_running_in(self):
        idle = Path(json.loads(self.wt("new", "idle", "--json").stdout)["path"])
        idx = Path(subprocess.run(["git", "rev-parse", "--absolute-git-dir"], cwd=idle, capture_output=True,
                                  text=True).stdout.strip()) / "index"
        old = time.time() - 3 * 86400
        os.utime(idx, (old, old))                                           # untouched for 3 days
        chat = subprocess.Popen(["sleep", "30"], cwd=idle)                  # a chat still open in it
        try:
            items = {i["text"]: i["detail"] for s in json.loads(self.wt("clean", "--json").stdout)["sections"]
                     for i in s["items"]}
            if not (Path("/proc/self/cwd").exists() or shutil.which("lsof")):
                self.skipTest("can't see working directories here")
            self.assertIn("a program is running in it", items.get(f"keep: {idle}", ""))
        finally:
            chat.kill()
            chat.wait()
        os.utime(idx, (old, old))                                           # the first clean's git status touched it
        items = {i["text"] for s in json.loads(self.wt("clean", "--json").stdout)["sections"] for i in s["items"]}
        self.assertIn(f"remove: {idle}", items)

    def take(self, cwd=None, check=True):
        p = self.wt("take", "--json", "--by", "test chat", cwd=cwd, check=check)
        return json.loads(p.stdout) if p.stdout.strip() else {}, p.returncode

    def build_and_push(self, wt, branch, name):
        git(wt, "switch", "-q", "-c", branch)
        (wt / name).write_text("work\n")
        git(wt, "add", name)
        git(wt, "commit", "-qm", f"{branch}: work")
        git(wt, "push", "-q", "-u", "origin", branch)

    def test_take_reuses_a_released_worktree_before_making_another(self):
        """Big repositories: one worktree per chat, not per ticket. A handover frees the worktree and its branch;
        the next chat reuses it (its installed dependencies with it) instead of making a new copy."""
        with open(self.proj / ".gitignore", "a") as f:
            f.write("\nnode_modules/\n")
        git(self.proj, "add", ".gitignore")
        git(self.proj, "commit", "-qm", "ignore deps")
        git(self.proj, "push", "-q", "origin", "main")
        first, _ = self.take()
        a = Path(first["path"])
        self.assertFalse(first["reused"])
        self.assertEqual((a / ".env").read_text(), "APP_MODE=local\n")
        (a / "node_modules").mkdir()
        (a / "node_modules" / "dep.js").write_text("installed\n")            # what makes a reuse cheap
        self.build_and_push(a, "5-fix", "fix.txt")
        rel = json.loads(self.wt("release", "--json", cwd=a).stdout)
        self.assertTrue(rel["released"])
        self.assertEqual(rel["branch_freed"], "5-fix")
        self.assertEqual(subprocess.run(["git", "branch", "--show-current"], cwd=a, capture_output=True,
                                        text=True).stdout.strip(), "")       # detached: the branch is free
        git(self.proj, "switch", "-q", "5-fix")                               # e.g. /test can take it now
        git(self.proj, "switch", "-q", "main")
        self.assertEqual(json.loads(self.wt("status", "--json").stdout)["free_worktrees"], 1)
        again, _ = self.take()
        self.assertTrue(again["reused"])
        self.assertEqual(Path(again["path"]).resolve(), a.resolve())
        self.assertTrue((a / "node_modules" / "dep.js").exists())
        self.assertFalse((a / "fix.txt").exists())                            # at fresh main, not the old branch
        other, _ = self.take()                                                # a second chat at the same time
        self.assertFalse(other["reused"])
        self.assertNotEqual(Path(other["path"]).resolve(), a.resolve())
        listed = {Path(w["path"]).resolve(): w["slot"] for w in json.loads(self.wt("list", "--json").stdout)}
        self.assertEqual(listed[a.resolve()], "taken")

    def test_release_refuses_while_work_would_be_lost(self):
        a = Path(self.take()[0]["path"])
        git(a, "switch", "-q", "-c", "6-start")
        (a / "wip.txt").write_text("not saved\n")
        p = self.wt("release", cwd=a, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("unsaved", p.stderr)
        git(a, "add", "wip.txt")
        git(a, "commit", "-qm", "#6: wip")
        p = self.wt("release", cwd=a, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("aren't pushed", p.stderr)
        self.assertEqual(subprocess.run(["git", "branch", "--show-current"], cwd=a, capture_output=True,
                                        text=True).stdout.strip(), "6-start")
        self.assertIn("nothing to release", self.wt("release").stdout)           # main folder

    def test_take_in_a_released_worktree_stays_unless_another_chat_took_it(self):
        a = Path(self.take()[0]["path"])
        self.wt("release", cwd=a)
        here, _ = self.take(cwd=a)                                            # "keep going" in the same chat
        self.assertTrue(here["here"])
        self.assertEqual(json.loads(self.wt("status", "--json", cwd=a).stdout)["slot"], "taken")
        self.wt("release", cwd=a)
        self.assertEqual(Path(self.take()[0]["path"]).resolve(), a.resolve())    # another chat took it meanwhile
        moved, _ = self.take(cwd=a)                                           # the first chat, later
        self.assertEqual(Path(moved["moved_from"]).resolve(), a.resolve())
        self.assertNotEqual(Path(moved["path"]).resolve(), a.resolve())

    def test_take_stops_at_max_worktrees(self):
        self.run_tool("settings", "--set", "max_worktrees=1", "--human", tool=self.installed_tool())
        a = Path(self.take()[0]["path"])
        full, code = self.take(check=False)
        self.assertEqual(code, 3)
        self.assertTrue(full["full"])
        self.assertEqual([Path(b["path"]).resolve() for b in full["busy"]], [a.resolve()])
        self.wt("release", cwd=a)
        self.assertEqual(Path(self.take()[0]["path"]).resolve(), a.resolve())

    def test_take_reuses_an_old_unmarked_worktree_with_nothing_to_lose(self):
        old = self.proj / ".claude/worktrees/old"                 # made by an agent tool, or before `take`
        git(self.proj, "worktree", "add", "-q", "--detach", str(old))
        recent = self.proj / ".claude/worktrees/recent"
        git(self.proj, "worktree", "add", "-q", "--detach", str(recent))
        self.age(old)
        got, _ = self.take()
        self.assertTrue(got["reused"])
        self.assertEqual(Path(got["path"]).resolve(), old.resolve())

    def test_release_frees_another_worktree_holding_a_branch(self):
        """Rework: the branch is checked out in a worktree an older chat never released."""
        a = Path(self.take()[0]["path"])
        self.build_and_push(a, "7-export", "export.txt")
        res = json.loads(self.wt("release", str(a), "--json").stdout)
        self.assertEqual(res["branch_freed"], "7-export")
        git(self.proj, "switch", "-q", "7-export")
        git(self.proj, "switch", "-q", "main")
        b = Path(self.take()[0]["path"])
        git(b, "switch", "-q", "-c", "8-wip")
        (b / "wip.txt").write_text("not saved\n")
        p = self.wt("release", str(b), check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("unsaved", p.stderr)

    def test_clean_keeps_a_free_worktree_for_a_week(self):
        a = Path(self.take()[0]["path"])
        self.wt("release", cwd=a)
        self.age(a, days=3)
        self.assertIn("free for the next chat", self.clean_items()[f"keep: {a.resolve()}"])
        self.age(a, days=8)
        self.assertIn(f"remove: {a.resolve()}", self.clean_items())

    def test_checkout_pr_detaches_the_branch_and_comes_back(self):
        bin_dir = self.tmp / "bin"
        install_fake_gh_projects(bin_dir)
        state = self.tmp / "gh-state.json"
        env = {**self.env, "PATH": f"{bin_dir}{os.pathsep}{self.env['PATH']}", "FAKE_GH_STATE": str(state)}
        self.run_tool("config", "--tracker", "github", "--github-repo", "example-org/example-app", "--team-key", "ACM",
                      tool=self.installed_tool(), env=env)
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "config")
        git(self.proj, "push", "-q", "origin", "main")
        git(self.proj, "switch", "-q", "-c", "12-fix-export")
        (self.proj / "docs/uat").mkdir(parents=True, exist_ok=True)
        (self.proj / "docs/uat/GH-12-fix-export.md").write_text("# UAT plan\n")
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "#12: fix")
        git(self.proj, "push", "-q", "origin", "12-fix-export")
        git(self.proj, "switch", "-q", "main")
        git(self.proj, "branch", "-D", "12-fix-export")
        state.write_text(json.dumps({"me": "tester", "projects": [], "issues": {}, "items": [], "next_issue": 1,
                                     "next_id": 1, "comments": [], "labels": [], "secrets": [], "prs": {
            "5": {"title": "#12: Fix export", "body": "Refs #12", "headRefName": "12-fix-export", "isDraft": False,
                  "state": "OPEN", "labels": [], "url": "https://pr/5"}}}))
        res = json.loads(self.run_tool("checkout-pr", "12", "--json", tool=self.installed_tool(), env=env).stdout)
        self.assertEqual(res["pr"], 5)
        self.assertEqual(res["uat_plan"], "docs/uat/GH-12-fix-export.md")
        self.assertTrue((self.proj / "docs/uat/GH-12-fix-export.md").exists())
        self.run_tool("checkout-pr", "--back", tool=self.installed_tool(), env=env)
        self.assertEqual(subprocess.run(["git", "branch", "--show-current"], cwd=self.proj, capture_output=True,
                                        text=True).stdout.strip(), "main")
        # Refuses to switch over unsaved work
        (self.proj / "README.md").write_text("changed\n")
        p = self.run_tool("checkout-pr", "12", tool=self.installed_tool(), env=env, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("unsaved changes", p.stderr)

    @unittest.skipUnless(shutil.which("gitleaks"), "needs gitleaks")
    def test_secret_hook_scans_the_worktree_being_committed(self):
        wt = Path(json.loads(self.wt("new", "w1", "--json").stdout)["path"])
        hook = str(self.proj / ".claude/hooks/block-secrets.sh")
        env = {**self.env, "CLAUDE_PROJECT_DIR": str(self.proj)}
        def run_hook(cwd_field, command="git commit -m x"):
            return subprocess.run(["bash", hook], cwd=self.proj, text=True, capture_output=True, env=env,
                                  input=json.dumps({"cwd": str(cwd_field), "tool_input": {"command": command}})).returncode
        # A secret in the worktree is caught, even though the main folder is clean
        (wt / "leak.py").write_text('key = "AKIA4XN7PQ2LMZ8RT6WB"\n')
        self.assertEqual(run_hook(wt), 2)
        self.assertEqual(run_hook(self.proj, f"git -C {wt} commit -m x"), 2)
        self.assertEqual(run_hook(self.proj, f"cd {wt} && git commit -m x"), 2)
        self.assertEqual(run_hook(self.proj, f'cd "{wt}" && echo "done" && git commit -m "x"'), 2)
        self.assertEqual(run_hook(self.proj, f"git -c user.name=x -C {wt} commit -m x"), 2)
        self.assertEqual(run_hook(wt, "WT=/nowhere; cd $WT && git commit -m x"), 2)      # unknown dir → session folder
        self.assertEqual(run_hook(wt, "git status"), 0)                                 # not a commit
        # Unrelated changes in the main folder don't block a clean worktree's commit
        (wt / "leak.py").unlink()
        (self.proj / "other.py").write_text('key = "AKIA4XN7PQ2LMZ8RT6WB"\n')
        self.assertEqual(run_hook(wt), 0)
        self.assertEqual(run_hook(self.proj), 2)

    def test_test_first_local_branch_then_publish(self):
        bin_dir = self.tmp / "bin"
        install_fake_gh_projects(bin_dir)
        state = self.tmp / "gh-state.json"
        env = {**self.env, "PATH": f"{bin_dir}{os.pathsep}{self.env['PATH']}", "FAKE_GH_STATE": str(state),
               "FAKE_GH_ORIGIN": str(self.origin)}
        tool = lambda *a, **kw: self.run_tool(*a, tool=self.installed_tool(), env=env, **kw)
        tool("config", "--tracker", "github", "--github-repo", "example-org/example-app", "--team-key", "ACM")
        tool("github-project", "--apply")
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "config")
        git(self.proj, "push", "-q", "origin", "main")
        n = json.loads(tool("issue", "create", "--stream", "bug", "--title", "Export crash", "--status", "UAT",
                            "--json").stdout)["number"]
        # The agent built it in its worktree: a local branch, no PR
        wt = Path(json.loads(tool("worktree", "new", "agent", "--json").stdout)["path"])
        git(wt, "switch", "-q", "-c", f"{n}-export-crash")
        (wt / "fix.txt").write_text("fixed\n")
        git(wt, "add", "fix.txt")
        git(wt, "commit", "-qm", f"#{n}: fix")
        res = json.loads(tool("checkout-pr", str(n), "--json").stdout)
        self.assertIsNone(res["pr"])
        self.assertEqual(res["branch"], f"{n}-export-crash")
        self.assertFalse(res["pushed"])
        self.assertTrue((self.proj / "fix.txt").exists())                       # the owner is testing it locally
        tool("checkout-pr", "--back")
        # publish needs the human's pass, the owner's folder, and exactly the tested commit
        self.assertNotEqual(tool("publish", str(n), check=False).returncode, 0)
        p = tool("publish", str(n), "--human", cwd=wt, check=False)
        self.assertIn("never from an agent's worktree", p.stderr)
        res = json.loads(tool("publish", str(n), "--human", "--json").stdout)
        st = json.loads(state.read_text())
        pr = next(p for p in st["prs"].values())
        self.assertEqual(pr["title"], f"#{n}: Export crash")
        self.assertIn({"name": "uat-passed"}, pr["labels"])
        self.assertIn(f"Refs #{n}", pr["body"])
        remote = subprocess.run(["git", "rev-parse", f"{n}-export-crash"], cwd=self.origin, capture_output=True,
                                text=True).stdout.strip()
        self.assertEqual(remote, res["commit"])                                 # the tested commit was pushed
        self.assertEqual(json.loads(tool("issue", "view", str(n), "--json").stdout)["issue"]["status"], "In Review")
        # The pass is recorded on exactly that commit, for the gate
        self.assertIn({"state": "success", "context": "uat", "sha": res["commit"]},
                      [{k: x[k] for k in ("state", "context", "sha")} for x in st["statuses"]])
        # A later failed test of the same commit withdraws the pass: ship can't bring the label back
        out = json.loads(tool("test-failed", str(n), "--human", "--json").stdout)
        self.assertTrue(any("removed uat-passed" in d for d in out["done"]))
        p = tool("ship", str(n), "--human", "--no-deploy", check=False)
        self.assertEqual(p.returncode, 1)
        self.assertIn("hasn't passed UAT", p.stdout + p.stderr)
        # A change pushed after the test is refused (unpushed local commits aren't the hand-over)
        (wt / "fix.txt").write_text("changed again\n")
        git(wt, "commit", "-qam", "more")
        git(wt, "push", "-q", "origin", f"{n}-export-crash")
        p = tool("publish", str(n), "--human", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("changed since it was tested", p.stderr)

    def test_test_first_batch_and_races(self):
        bin_dir = self.tmp / "bin"
        install_fake_gh_projects(bin_dir)
        state = self.tmp / "gh-state.json"
        env = {**self.env, "PATH": f"{bin_dir}{os.pathsep}{self.env['PATH']}", "FAKE_GH_STATE": str(state),
               "FAKE_GH_ORIGIN": str(self.origin), "HAAM_POLL_SECONDS": "0", "HAAM_CHECKS_GRACE_SECONDS": "30"}
        tool = lambda *a, **kw: self.run_tool(*a, tool=self.installed_tool(), env=env, **kw)
        tool("config", "--tracker", "github", "--github-repo", "example-org/example-app", "--team-key", "ACM")
        tool("github-project", "--apply")
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "config")
        git(self.proj, "push", "-q", "origin", "main")
        a = json.loads(tool("issue", "create", "--stream", "bug", "--title", "Crash A", "--json").stdout)["number"]
        b = json.loads(tool("issue", "create", "--stream", "bug", "--title", "Crash B", "--status", "Ready",
                            "--json").stdout)["number"]
        # One batch branch, named after the first issue; the second issue's claim comment names it.
        branch = f"{a}-epic-crashes"
        tool("issue", "claim", str(b), "--tool", "test", "--branch", branch)
        wt = Path(json.loads(tool("worktree", "new", "agent", "--json").stdout)["path"])
        git(wt, "switch", "-q", "-c", branch)
        (wt / "fix.txt").write_text("fixed\n")
        git(wt, "add", "fix.txt")
        git(wt, "commit", "-qm", f"#{a} #{b}: fix")
        git(wt, "push", "-q", "-u", "origin", branch)
        git(wt, "commit", "-q", "--allow-empty", "-m", "not pushed yet")      # local differs from GitHub
        git(self.proj, "branch", "-q", f"spike/{a}-try")                       # spikes never count
        git(self.proj, "branch", "-q", f"{a}-old-attempt")                     # a leftover only on this computer
        res = json.loads(tool("checkout-pr", str(b), "--json").stdout)
        self.assertEqual(res["branch"], branch)
        self.assertTrue(res["pushed"])                                          # GitHub's copy is the hand-over
        self.assertIn("differs from GitHub", res["note"])
        tool("checkout-pr", "--back")
        res = json.loads(tool("checkout-pr", str(a), "--json").stdout)          # the lead: GitHub's branch wins
        self.assertEqual(res["branch"], branch)
        self.assertIn(f"Ignoring {a}-old-attempt", res["note"])
        tool("checkout-pr", "--back")
        # A bad --also stops before anything is pushed or opened
        p = tool("publish", str(b), "--human", "--also", "x1", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse(json.loads(state.read_text()).get("prs"))
        res = json.loads(tool("publish", str(b), "--human", "--json").stdout)
        self.assertEqual(res["issues"], [f"#{a}", f"#{b}"])                    # the whole batch, lead first
        st = json.loads(state.read_text())
        num, pr = next(iter(st["prs"].items()))
        self.assertEqual(pr["title"], f"#{a} #{b}: Crash A")
        # A stale release-gate failure right after a label change is the gate re-running, not a failed check
        st["prs"][num]["checks"] = [{"name": "ci", "bucket": "pass"}, {"name": "release-gate", "bucket": "fail"}]
        state.write_text(json.dumps(st))
        p = tool("ship", str(b), "--human", "--no-deploy", "--wait", "0.01", check=False)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        st = json.loads(state.read_text())
        del st["prs"][num]["checks"]
        # ship on a just-opened PR waits for the checks to start instead of stopping; and if the gate dropped
        # uat-passed in a race, ship puts it back, because the tested head carries the owner's `uat` status
        st["no_checks"] = 1
        st["prs"][num]["labels"] = []
        state.write_text(json.dumps(st))
        p = tool("ship", str(b), "--human", "--no-deploy", check=False)
        self.assertNotIn("No checks have started", p.stdout + p.stderr)
        self.assertIn("Put back 'uat-passed'", p.stdout + p.stderr)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        # An agent push after the test: no `uat` status on the new head, so ship refuses
        tool("checkout-pr", str(b), "--branch", branch)
        tool("checkout-pr", "--back")
        st = json.loads(state.read_text())
        st["prs"][num].update(labels=[], state="OPEN")
        state.write_text(json.dumps(st))
        git(wt, "push", "-q", "origin", branch)
        p = tool("ship", str(b), "--human", "--no-deploy", check=False)
        self.assertEqual(p.returncode, 1)
        self.assertIn("hasn't passed UAT", p.stdout + p.stderr)

    def test_release_grouping_one_pr_for_everything_passed(self):
        bin_dir = self.tmp / "bin"
        install_fake_gh_projects(bin_dir)
        state = self.tmp / "gh-state.json"
        env = {**self.env, "PATH": f"{bin_dir}{os.pathsep}{self.env['PATH']}", "FAKE_GH_STATE": str(state),
               "FAKE_GH_ORIGIN": str(self.origin), "HAAM_POLL_SECONDS": "0"}
        tool = lambda *a, **kw: self.run_tool(*a, tool=self.installed_tool(), env=env, **kw)
        tool("config", "--tracker", "github", "--github-repo", "example-org/example-app", "--team-key", "ACM")
        tool("settings", "--set", "grouping=release", "--set", "worktree_cleanup=manual", "--human")
        tool("github-project", "--apply")
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "config")
        git(self.proj, "push", "-q", "origin", "main")
        nums = []
        for title, fname in (("Fix A", "a.txt"), ("Fix B", "b.txt")):
            n = json.loads(tool("issue", "create", "--stream", "bug", "--title", title, "--status", "UAT",
                                "--json").stdout)["number"]
            nums.append(n)
            git(self.proj, "switch", "-q", "-c", f"{n}-fix", "main")
            (self.proj / fname).write_text(title + "\n")
            git(self.proj, "add", fname)
            git(self.proj, "commit", "-qm", f"#{n}: fix")
            git(self.proj, "push", "-q", "-u", "origin", f"{n}-fix")
            git(self.proj, "switch", "-q", "main")
            tool("checkout-pr", str(n))
            tool("checkout-pr", "--back")
            res = json.loads(tool("publish", str(n), "--human", "--json").stdout)
            self.assertTrue(res["release"])                                    # no PR per change
        self.assertFalse(json.loads(state.read_text()).get("prs"))
        st = json.loads(state.read_text())
        st["checks_pending"] = 3
        state.write_text(json.dumps(st))
        res = tool("ship", "--all", "--human", "--wait", "0", check=False)       # checks still running: run again
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        st = json.loads(state.read_text())
        st["checks_pending"] = 3
        state.write_text(json.dumps(st))
        res = tool("ship", "--all", "--human", "--wait", "0", check=False)       # same release, not a second one
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn("Carrying on with release PR", res.stdout)
        self.assertEqual(len(json.loads(state.read_text())["prs"]), 1)
        st = json.loads(state.read_text())
        st["checks_pending"] = 0
        state.write_text(json.dumps(st))
        res = tool("ship", "--all", "--human", "--abandon-release", check=False)  # drop it, build a fresh one
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("dropped (you asked to abandon it)", res.stdout)
        st = json.loads(state.read_text())
        self.assertEqual(sorted(p["state"] for p in st["prs"].values()), ["CLOSED", "MERGED"])
        rel = [p for p in st["prs"].values() if p["state"] == "MERGED"]
        self.assertEqual(len(rel), 1)                                          # one release PR shipped
        self.assertTrue(rel[0]["headRefName"].startswith("release/"))
        self.assertEqual(rel[0]["title"].split(":")[0], f"#{nums[0]} #{nums[1]}")
        self.assertEqual(rel[0]["state"], "MERGED")
        self.assertEqual(len(st["approvals"]), 1)                              # one deploy
        for n in nums:
            self.assertEqual(st["issues"][str(n)]["state"], "CLOSED")
            self.assertIn(f"repos/example-org/example-app/git/refs/heads/{n}-fix", st["deleted_refs"])
        tested = json.loads((self.proj / ".haam/tested.json").read_text())
        self.assertFalse(tested.get("passed"))
        # Both changes are in the release branch that was merged
        files = subprocess.run(["git", "ls-tree", "--name-only", rel[0]["headRefName"]], cwd=self.origin,
                               capture_output=True, text=True).stdout.split()
        self.assertTrue({"a.txt", "b.txt"} <= set(files))

    def release_project(self, deploy_manual=False):
        """A GitHub Projects project with grouping release, its origin and the fake gh; returns (tool, state)."""
        bin_dir = self.tmp / "bin"
        install_fake_gh_projects(bin_dir)
        state = self.tmp / "gh-state.json"
        env = {**self.env, "PATH": f"{bin_dir}{os.pathsep}{self.env['PATH']}", "FAKE_GH_STATE": str(state),
               "FAKE_GH_ORIGIN": str(self.origin), "HAAM_POLL_SECONDS": "0"}
        tool = lambda *a, **kw: self.run_tool(*a, tool=self.installed_tool(), env=env, **kw)
        tool("config", "--tracker", "github", "--github-repo", "example-org/example-app", "--team-key", "ACM")
        tool("settings", "--set", "grouping=release", "--set", "worktree_cleanup=manual", "--human")
        if deploy_manual:
            tool("config", "--deploy", "manual", "--human")
        tool("github-project", "--apply")
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "config")
        git(self.proj, "push", "-q", "origin", "main")
        return tool, state

    def pass_change(self, tool, title, files):
        """An issue in UAT whose branch writes `files` ({name: text}), tested and passed by the owner."""
        n = json.loads(tool("issue", "create", "--stream", "bug", "--title", title, "--status", "UAT",
                            "--json").stdout)["number"]
        git(self.proj, "switch", "-q", "-c", f"{n}-fix", "main")
        for name, text in files.items():
            (self.proj / name).parent.mkdir(parents=True, exist_ok=True)
            (self.proj / name).write_text(text)
            git(self.proj, "add", name)
        git(self.proj, "commit", "-qm", f"#{n}: fix")
        git(self.proj, "push", "-q", "-u", "origin", f"{n}-fix")
        git(self.proj, "switch", "-q", "main")
        tool("checkout-pr", str(n))
        tool("checkout-pr", "--back")
        tool("publish", str(n), "--human", "--json")
        return n

    def test_release_plan_and_a_clash_the_owner_decides(self):
        """B3: `ship --plan` shows the exact release with no side effects; two passed changes that clash stop the
        release with a question instead of the sort order picking; --first answers it."""
        tool, state = self.release_project()
        a = self.pass_change(tool, "Fix A", {"shared.txt": "from A\n", "a.txt": "A\n"})
        b = self.pass_change(tool, "Fix B", {"shared.txt": "from B\n"})
        c = self.pass_change(tool, "Fix C", {"c.txt": "C\n", "db/migrations/001.sql": "create table t();\n"})
        before = state.read_text()
        heads = git_out(self.origin, "for-each-ref", "--format=%(refname)", "refs/heads")
        plan = tool("ship", "--all", "--plan", check=False)
        self.assertEqual(plan.returncode, 3, plan.stdout + plan.stderr)          # a clash: the owner's word is needed
        self.assertIn(f"1. #{a}: Fix A", plan.stdout)
        self.assertIn(f"2. #{c}: Fix C", plan.stdout)
        self.assertIn(f"#{b} and #{a} change the same lines", plan.stdout)
        self.assertIn("db/migrations/001.sql", plan.stdout)
        self.assertIn("Looks like database migrations", plan.stdout)
        js = json.loads(tool("ship", "--all", "--plan", "--json", check=False).stdout)
        self.assertEqual([x["key"] for x in js["in"]], [f"#{a}", f"#{c}"])
        self.assertEqual(js["clashes"], [{"key": f"#{b}", "with": f"#{a}"}])
        self.assertEqual(state.read_text(), before, "the plan changed nothing on GitHub")
        self.assertEqual(git_out(self.origin, "for-each-ref", "--format=%(refname)", "refs/heads"), heads)
        self.assertFalse((self.proj / ".haam/release-plan").exists())

        res = tool("ship", "--all", "--human", check=False)                       # never left to the sort order
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("Two passed changes clash", res.stdout)
        self.assertFalse(json.loads(state.read_text()).get("prs"))

        plan = tool("ship", "--all", "--plan", "--first", str(b), check=False)
        self.assertEqual(plan.returncode, 0, plan.stdout + plan.stderr)
        self.assertIn(f"1. #{b}: Fix B", plan.stdout)
        self.assertIn(f"Left out: #{a}: clashes with #{b}, which you put first", plan.stdout)
        res = tool("ship", "--all", "--human", "--first", str(b), check=False)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        rel = [p for p in json.loads(state.read_text())["prs"].values() if p["state"] == "MERGED"]
        self.assertEqual(rel[0]["title"].split(":")[0], f"#{b} #{c}")
        self.assertIn(f"Not in this release: #{a}", rel[0]["body"])
        tested = json.loads((self.proj / ".haam/tested.json").read_text())
        self.assertEqual(list(tested["passed"]), [f"#{a}"], "A is still passed, for after its rebase")

    def test_a_new_release_while_an_earlier_one_waits_for_its_deploy(self):
        """B2: with deploy manual, a merged release waiting for the owner's deploy doesn't hold up the next one, and
        one `--live` closes every release the deployed commit contains."""
        tool, state = self.release_project(deploy_manual=True)
        a = self.pass_change(tool, "Fix A", {"a.txt": "A\n"})
        res = tool("ship", "--all", "--human", check=False)
        self.assertEqual(res.returncode, 3, res.stdout + res.stderr)              # merged, waiting for the deploy
        b = self.pass_change(tool, "Fix B", {"b.txt": "B\n"})
        plan = tool("ship", "--all", "--plan", check=False)
        self.assertIn("Merged and waiting for the deploy", plan.stdout)
        self.assertIn(f"1. #{b}: Fix B", plan.stdout)
        self.assertNotIn(f"#{a}: Fix A", plan.stdout)
        res = tool("ship", "--all", "--human", check=False)
        self.assertEqual(res.returncode, 3, res.stdout + res.stderr)
        self.assertIn("Release PR opened with", res.stdout)
        prs = json.loads(state.read_text())["prs"]
        self.assertEqual(sorted(p["state"] for p in prs.values()), ["MERGED", "MERGED"])
        res = tool("ship", "--all", "--human", check=False)                       # nothing new: still waiting
        self.assertEqual(res.returncode, 3, res.stdout + res.stderr)
        self.assertIn("Nothing new has passed", res.stdout)
        res = tool("ship", "--all", "--human", "--live", check=False)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("Live: release PRs", res.stdout)
        st = json.loads(state.read_text())
        for n in (a, b):
            self.assertEqual(st["issues"][str(n)]["state"], "CLOSED")
        tested = json.loads((self.proj / ".haam/tested.json").read_text())
        self.assertFalse(tested.get("passed"))
        self.assertFalse(tested.get("awaiting_live"))

    def test_cadence_says_when_a_release_or_a_build_is_due(self):
        """B1: a release is due at release_after_passed passed changes, or when the oldest waited release_after_days;
        a release target counts the changes touching its paths since its last build. Nothing is changed."""
        tool, state = self.release_project()
        tool("settings", "--set", "release_after_passed=2", "--set", "release_after_days=3", "--human")
        tool("config", "--release-target", "app=apps/phone/**", "--human")
        git(self.proj, "commit", "-qam", "cadence")
        git(self.proj, "push", "-q", "origin", "main")
        a = self.pass_change(tool, "Fix A", {"apps/phone/a.txt": "A\n"})
        rep = json.loads(tool("cadence", "--json").stdout)
        self.assertFalse(rep["due"], rep)
        self.assertEqual(rep["passed"], [f"#{a}"])
        self.assertEqual(rep["targets"][0]["count"], 1)
        self.assertFalse(rep["targets"][0]["due"])
        b = self.pass_change(tool, "Fix B", {"apps/phone/b.txt": "B\n", "web.txt": "w\n"})
        out = tool("cadence").stdout
        self.assertIn("A release is due", out)
        self.assertIn("2 changes passed", out)
        self.assertIn("app: 2 change(s)", out)
        self.assertIn("a build is due", out)
        p = tool("cadence", "--built", "app", check=False)
        self.assertNotEqual(p.returncode, 0)                                     # the owner's word: --human
        tool("cadence", "--built", "app", "--human")
        rep = json.loads(tool("cadence", "--json").stdout)
        self.assertEqual(rep["targets"][0]["count"], 2, "passed changes not built yet still count")
        # One change, waiting 5 days: due by age.
        tf = self.proj / ".haam/tested.json"
        data = json.loads(tf.read_text())
        data["passed"].pop(f"#{b}")
        data["passed"][f"#{a}"]["on"] = time.strftime("%Y-%m-%d", time.localtime(time.time() - 5 * 86400))
        tf.write_text(json.dumps(data))
        rep = json.loads(tool("cadence", "--json").stdout)
        self.assertTrue(rep["due"], rep)
        self.assertIn("waited 5 days", rep["reasons"][0])
        self.assertFalse(json.loads(state.read_text()).get("prs"), "cadence changed nothing on GitHub")

    def test_config_owner_flags_need_human(self):
        tool = self.installed_tool()
        self.run_tool("config", "--product", "Acme", "--team-key", "ACM", "--github-repo", "example-org/example-app",
                      tool=tool)
        p = self.run_tool("config", "--deploy", "manual", tool=tool, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("--human", p.stderr)
        self.run_tool("config", "--product", "Acme 2", tool=tool)               # ordinary fields are fine
        self.run_tool("config", "--deploy", "manual", "--human", tool=tool)
        self.assertEqual(json.loads((self.proj / "haam.config.json").read_text())["deploy"], "manual")
        wt = Path(json.loads(self.wt("new", "w2", "--json").stdout)["path"])
        p = self.run_tool("config", "--max-in-uat", "50", "--human", tool=tool, cwd=wt, check=False)
        self.assertNotEqual(p.returncode, 0)

    def test_overlap_finds_waiting_branches_with_the_same_files(self):
        bin_dir = self.tmp / "bin"
        install_fake_gh_projects(bin_dir)
        state = self.tmp / "gh-state.json"
        env = {**self.env, "PATH": f"{bin_dir}{os.pathsep}{self.env['PATH']}", "FAKE_GH_STATE": str(state)}
        tool = lambda *a, **kw: self.run_tool(*a, tool=self.installed_tool(), env=env, **kw)
        tool("config", "--tracker", "github", "--github-repo", "example-org/example-app", "--team-key", "ACM")
        tool("github-project", "--apply")
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "config")
        git(self.proj, "push", "-q", "origin", "main")
        for title, path in (("Login fix", "src/auth/login.py"), ("Report fix", "src/reports/pdf.py")):
            n = json.loads(tool("issue", "create", "--stream", "bug", "--title", title, "--status", "UAT",
                                "--json").stdout)["number"]
            git(self.proj, "switch", "-q", "-c", f"{n}-fix", "main")
            (self.proj / path).parent.mkdir(parents=True, exist_ok=True)
            (self.proj / path).write_text("x\n")
            git(self.proj, "add", path)
            git(self.proj, "commit", "-qm", f"#{n}: fix")
            git(self.proj, "push", "-q", "-u", "origin", f"{n}-fix")
            git(self.proj, "switch", "-q", "main")
        res = json.loads(tool("overlap", "--files", "src/auth/,docs/x.md", "--json").stdout)
        self.assertEqual(len(res["waiting"]), 2)
        self.assertEqual(len(res["overlapping"]), 1)
        self.assertTrue(res["overlapping"][0].endswith("-fix"))
        hit = next(w for w in res["waiting"] if w["overlap"])
        self.assertEqual(hit["overlap"], ["src/auth/login.py"])
        self.assertIn("No overlap", tool("overlap", "--files", "src/billing/**").stdout)
        res = json.loads(tool("overlap", "--files", "src/reports/pdf.py", "--branch", res["overlapping"][0],
                              "--json").stdout)
        self.assertEqual(res["overlapping"], [])                             # only the branch given is compared

    def test_production_lists_production_code_changes(self):
        tool = self.installed_tool()
        self.run_tool("config", "--product", "Acme", "--team-key", "ACM", "--github-repo", "example-org/example-app", tool=tool)
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "config")
        git(self.proj, "push", "-q", "origin", "main")
        git(self.proj, "switch", "-q", "-c", "spike/7-voice", "main")
        for f in ("prototypes/voice/app.py", "tests/test_voice.py", "docs/notes.md", "src/voice.py"):
            (self.proj / f).parent.mkdir(parents=True, exist_ok=True)
            (self.proj / f).write_text("x\n")
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "spike")
        res = json.loads(self.run_tool("production", "--json", tool=tool).stdout)
        self.assertEqual(res["production"], ["src/voice.py"])
        self.assertTrue(res["spike"])
        self.assertIn("can't ship as it is", self.run_tool("production", tool=tool).stdout)
        self.assertEqual(self.run_tool("production", "--check", tool=tool, check=False).returncode, 1)
        # The project narrows production code to src/; changing it later needs the owner
        git(self.proj, "switch", "-q", "main")
        p = self.run_tool("config", "--production", "lib/**", tool=tool, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.run_tool("config", "--production", "src/**", "--not-production", "src/fixtures/**", "--human", tool=tool)
        cfg = json.loads((self.proj / "haam.config.json").read_text())
        self.assertEqual(cfg["production_paths"], ["src/**"])
        self.assertIn("src/fixtures/**", cfg["non_production_paths"])
        self.assertIn("prototypes/**", cfg["non_production_paths"])
        self.assertNotEqual(self.run_tool("config", "--not-production", "x/**", tool=tool, check=False).returncode, 0)
        self.run_tool("config", "--remove-not-production", "docs/**", "--human", tool=tool)
        self.assertNotIn("docs/**", json.loads((self.proj / "haam.config.json").read_text())["non_production_paths"])
        # publish refuses a spike the owner tried
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "settings")
        self.run_tool("checkout-pr", "APP-7", "--branch", "spike/7-voice", tool=tool)
        p = self.run_tool("publish", "APP-7", "--human", tool=tool, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("prototype", p.stdout + p.stderr)

    def test_ship_refuses_in_an_agents_worktree(self):
        wt = Path(json.loads(self.wt("new", "w1", "--json").stdout)["path"])
        p = self.run_tool("ship", "12", "--human", tool=self.installed_tool(), cwd=wt, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("never from an agent's worktree", p.stderr)

    def test_doctor_reports_parallel_chat_setup(self):
        out = json.loads(self.run_tool("doctor", "--json", tool=self.installed_tool()).stdout)
        sec = next(s for s in out["sections"] if s["title"] == "Parallel chats")
        status = {i["text"]: i["status"] for i in sec["items"]}
        self.assertEqual(status[".worktreeinclude"], "ok")
        self.assertEqual(status[".claude/worktrees/ is git-ignored"], "ok")


class TestExclusive(ToolTestCase):
    """haam.py exclusive: one heavy run at a time on this machine, shared by every worktree."""

    def setUp(self):
        super().setUp()
        (self.proj / "haam.config.json").write_text(json.dumps({"heavy_runs": ["heavy-marker"]}))
        self.lock_dir = self.proj / ".git" / "haam-exclusive.lock"

    def ex(self, who, *cmd, quiet="0.3", cwd=None, check=False):
        return self.run_tool("exclusive", who, "--quiet", quiet, "--", *cmd, cwd=cwd, check=check)

    def py(self, code):
        return [sys.executable, "-c", code]

    def test_lock_released_after_success_and_failure(self):
        p = self.ex("chat A", *self.py("import os,sys; print(os.path.isdir(sys.argv[1]))"), str(self.lock_dir),
                    check=True)
        self.assertEqual(p.stdout.strip(), "True")                           # held while the command runs
        self.assertFalse(self.lock_dir.exists())
        p = self.ex("chat A", *self.py("import sys; sys.exit(3)"))
        self.assertEqual(p.returncode, 3)                                    # the command's own exit code
        self.assertFalse(self.lock_dir.exists())

    def test_lock_released_when_interrupted(self):
        pidfile = self.tmp / "child.pid"
        a = subprocess.Popen([sys.executable, str(TOOL), "exclusive", "chat A", "--quiet", "0.2", "--",
                              *self.py("import os,sys,time; open(sys.argv[1],'w').write(str(os.getpid())); time.sleep(60)"),
                              str(pidfile)], cwd=self.proj, env=self.env, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if pidfile.exists() and pidfile.read_text():
                break
            time.sleep(0.1)
        self.assertTrue(self.lock_dir.exists())
        a.send_signal(signal.SIGTERM)
        a.wait(timeout=20)
        self.assertFalse(self.lock_dir.exists())
        child = int(pidfile.read_text())
        for _ in range(50):
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        else:
            self.fail("the command was left running")

    def test_second_caller_waits_for_the_first_even_from_another_worktree(self):
        wt = self.tmp / "wt"
        git(self.proj, "worktree", "add", "-q", "--detach", str(wt))
        (wt / "haam.config.json").write_text(json.dumps({"heavy_runs": ["heavy-marker"]}))
        marks = self.tmp / "marks"
        a = subprocess.Popen([sys.executable, str(TOOL), "exclusive", "chat A", "--quiet", "0.2", "--",
                              *self.py("import sys,time; time.sleep(1.5); open(sys.argv[1],'a').write('A-end %f\\n' % time.time())"),
                              str(marks)], cwd=self.proj, env=self.env, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if self.lock_dir.exists():
                break
            time.sleep(0.05)
        p = self.ex("chat B", *self.py("import sys,time; open(sys.argv[1],'a').write('B-start %f\\n' % time.time())"),
                    str(marks), cwd=wt, check=True)
        a.wait(timeout=20)
        self.assertIn("Waiting for chat A", p.stderr)
        t = dict(line.split() for line in marks.read_text().splitlines())
        self.assertGreaterEqual(float(t["B-start"]), float(t["A-end"]))

    def test_never_waits_for_itself(self):
        start = time.time()
        # Its own command line, and the shell around it, both match the heavy-run pattern
        p = subprocess.run(["bash", "-c", f"'{sys.executable}' '{TOOL}' exclusive me --quiet 0.3 -- "
                                          f"bash -c 'echo heavy-marker; sleep 0.5'"],
                           cwd=self.proj, env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertLess(time.time() - start, 8)
        self.assertNotIn("Waiting", p.stderr)

    def test_waits_for_a_heavy_run_that_skips_the_lock(self):
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(2)", "heavy-marker"],
                                 start_new_session=True)
        try:
            p = self.ex("chat B", *self.py("import time; print(time.time())"), check=True)
            self.assertIn("other heavy run", p.stderr)
            self.assertIsNotNone(other.poll())                               # it ran only after the other finished
        finally:
            other.kill()

    def test_takes_over_a_lock_whose_owner_died(self):
        self.lock_dir.mkdir()
        (self.lock_dir / "owner").write_text(json.dumps({"who": "a crashed chat", "pid": 999999,
                                                         "host": os.uname().nodename, "since": "earlier"}))
        p = self.ex("chat A", "true", check=True)
        self.assertIn("a crashed chat", p.stderr)
        self.assertFalse(self.lock_dir.exists())

    def test_gives_up_after_the_timeout(self):
        holder = subprocess.Popen(["sleep", "60"])                          # another chat: alive, not our ancestor
        try:
            self.lock_dir.mkdir()
            (self.lock_dir / "owner").write_text(json.dumps({"who": "chat A", "pid": holder.pid,
                                                             "host": os.uname().nodename, "since": "now"}))
            p = self.run_tool("exclusive", "chat B", "--timeout", "0.02", "--", "true", check=False)
            self.assertEqual(p.returncode, 124)
            self.assertTrue(self.lock_dir.exists())                          # someone else's lock is left alone
        finally:
            holder.kill()
            holder.wait()

    def test_nested_exclusive_runs_straight_through(self):
        """A command run through exclusive that itself calls exclusive (a check script that takes the lock for its
        heavy steps) must not wait for its own parent: before, it waited until the timeout, and everyone behind it."""
        inner = (f"'{sys.executable}' '{TOOL}' exclusive inner --timeout 0.1 -- "
                 f"'{sys.executable}' -c 'print(\"inner ran\")'")
        for how, cmd in (("env", inner), ("ancestors", f"env -u HAAM_EXCLUSIVE_HELD {inner}")):
            with self.subTest(how):
                start = time.time()
                p = self.ex("outer", "bash", "-c", cmd, check=True)
                self.assertIn("inner ran", p.stdout)
                self.assertIn("running straight through", p.stderr)
                self.assertLess(time.time() - start, 5)
                self.assertFalse(self.lock_dir.exists())                     # the outer run still releases it

    def test_a_stale_held_variable_does_not_skip_the_queue(self):
        holder = subprocess.Popen(["sleep", "60"])
        try:
            self.lock_dir.mkdir()
            (self.lock_dir / "owner").write_text(json.dumps({"who": "chat A", "pid": holder.pid,
                                                             "host": os.uname().nodename, "since": "now"}))
            env = {**self.env, "HAAM_EXCLUSIVE_HELD": f"{os.getpid()}@{self.lock_dir.resolve()}"}
            p = self.run_tool("exclusive", "chat B", "--timeout", "0.02", "--", "true", env=env, check=False)
            self.assertEqual(p.returncode, 124)                              # not chat A's child: waits its turn
        finally:
            holder.kill()
            holder.wait()

    def test_config_adds_heavy_runs(self):
        (self.proj / "haam.config.json").unlink()
        self.run_tool("config", "--product", "Acme", "--heavy-run", "make (check|test-integration)")
        self.assertEqual(json.loads((self.proj / "haam.config.json").read_text())["heavy_runs"],
                         ["make (check|test-integration)"])
        self.run_tool("config", "--clear-heavy-runs")
        self.assertEqual(json.loads((self.proj / "haam.config.json").read_text())["heavy_runs"], [])


class TestAgentsVerify(ToolTestCase):
    """uat: agents-verify: the lane rule, the hand-over, the verifier's own marks, a later push, pulling back."""

    def setUp(self):
        super().setUp()
        self.origin = self.tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        git(self.proj, "remote", "set-url", "origin", str(self.origin))
        bin_dir = self.tmp / "bin"
        install_fake_gh_projects(bin_dir)
        self.state = self.tmp / "gh-state.json"
        self.env = {**self.env, "PATH": f"{bin_dir}{os.pathsep}{self.env['PATH']}", "FAKE_GH_STATE": str(self.state),
                    "FAKE_GH_ORIGIN": str(self.origin)}
        self.install()
        self.tool("config", "--product", "Acme", "--tracker", "github", "--team-key", "ACM",
                  "--github-repo", "example-org/example-app", "--owner", "octocat")
        self.tool("github-project", "--apply")
        (self.proj / "apps/mobile").mkdir(parents=True)
        (self.proj / "apps/mobile/screen.txt").write_text("a screen\n")
        (self.proj / "src").mkdir()
        (self.proj / "src/app.py").write_text("print('hi')\n")
        self.push_main("adopt HAAM")

    def tool(self, *args, **kw):
        return self.run_tool(*args, tool=self.installed_tool(), **kw)

    def gh(self):
        return json.loads(self.state.read_text())

    def push_main(self, msg):
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", msg)
        git(self.proj, "push", "-q", "-u", "origin", "main")

    def lane_on(self, shadow=0, *more):
        self.tool("settings", "--set", "grouping=release", "--set", "owner_test_paths=phones=apps/mobile/**", "--set", "uat=agents-verify",
                  "--set", f"agents_verify_shadow={shadow}", *more, "--human")
        self.push_main("settings: agents verify")

    def ticket(self, title="Fix the export", status="Ready"):
        return json.loads(self.tool("issue", "create", "--stream", "bug", "--title", title, "--status", status,
                                    "--json").stdout)["number"]

    def build(self, n, files=None, cases=("test", "test"), msg=None, rename=None, plan=True, lines=True, also=()):
        """The builder's branch on origin: a code commit, then the plan naming it under Agent pre-check. cases: where
        each case of the plan can be shown (the `Where` column; None: a plan without that column); also: more code
        commits before the plan, as (message, {path: text})."""
        branch = f"{n}-change"
        git(self.proj, "switch", "-q", "-c", branch, "origin/main")
        for path, text in (files or {"src/app.py": f"print('fixed {n}')\n"}).items():
            (self.proj / path).parent.mkdir(parents=True, exist_ok=True)
            (self.proj / path).write_text(text)
        if rename:
            git(self.proj, "mv", *rename)
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", msg or f"#{n}: fix")
        for more_msg, more_files in also:
            for path, text in more_files.items():
                (self.proj / path).parent.mkdir(parents=True, exist_ok=True)
                (self.proj / path).write_text(text)
            git(self.proj, "add", "-A")
            git(self.proj, "commit", "-qm", more_msg)
        code_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.proj, capture_output=True,
                                  text=True).stdout.strip()
        if plan:
            head_lines = [f"- **Verified at:** {code_sha}", "- **Risk:** low: one line",
                          "- **Undo:** revert the commit"] if lines else []
            table = ("| # | AC | Steps | Expected result | Pass? |\n|---|---|---|---|---|\n| 1 | AC1 | Risk: none \\| here | ok | [ ] |\n"
                     if cases is None else
                     "| # | AC | Steps | Expected result | Where | Pass? |\n|---|---|---|---|---|---|\n"
                     + "".join(f"| {k} | AC{k} | do \\| it | see it | {where} | [ ] |\n"
                               for k, where in enumerate(cases, 1)))
            (self.proj / f"docs/uat/GH-{n}-change.md").write_text(
                "# UAT plan\n\n## Test cases\n" + table + "\n## Agent pre-check\n" + "\n".join(head_lines) + "\n")
            git(self.proj, "add", "-A")
            git(self.proj, "commit", "-qm", f"#{n}: UAT plan")
        git(self.proj, "push", "-q", "origin", branch)
        git(self.proj, "switch", "-q", "main")
        return branch, self.tip(branch)

    def tip(self, branch):
        return subprocess.run(["git", "rev-parse", branch], cwd=self.origin, capture_output=True, text=True).stdout.strip()

    def lane(self, n):
        return self.run_json("lane", str(n), tool=self.installed_tool())

    def issue(self, n):
        return self.run_json("issue", "view", str(n), tool=self.installed_tool())["issue"]

    def comments(self, n):
        return [c["body"] for c in self.gh()["comments"] if c["issue"] == n]

    def claim(self, n, phase="verify", tool="Codex"):
        return self.run_json("issue", "claim", str(n), "--for", phase, "--tool", tool, tool=self.installed_tool())["claim"]

    def handover(self, n, check=True):
        return self.tool("handover", str(n), "--json", check=check)

    def test_settings_refuse_the_lane_without_the_owner_or_the_areas(self):
        p = self.tool("settings", "--set", "uat=agents-verify", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("--human", p.stderr)
        p = self.tool("settings", "--set", "uat=agents-verify", "--human", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("needs owner_test_paths", p.stderr)
        p = self.tool("settings", "--set", "owner_test_paths=gates=AGENTS.md", "--set", "uat=agents-verify", "--human",
                      check=False)
        self.assertIn("needs grouping release", p.stderr)
        self.tool("settings", "--set", "owner_test_paths=phones=apps/mobile/**,apps/watch/**", "--set", "grouping=release",
                  "--set", "owner_test_paths=gates=AGENTS.md", "--set", "uat=agents-verify", "--human")
        cfg = json.loads((self.proj / "haam.config.json").read_text())
        self.assertEqual(cfg["owner_test_paths"], {"phones": ["apps/mobile/**", "apps/watch/**"], "gates": ["AGENTS.md"]})
        self.assertEqual(cfg["uat"], "agents-verify")
        p = self.tool("settings", "--set", "owner_test_paths=", "--human", check=False)    # can't empty it while on
        self.assertIn("needs owner_test_paths", p.stderr)
        self.tool("settings", "--set", "owner_test_paths=gates=", "--human")                # one area out
        self.assertEqual(json.loads((self.proj / "haam.config.json").read_text())["owner_test_paths"],
                         {"phones": ["apps/mobile/**", "apps/watch/**"]})
        self.assertIn("owner_test_paths   phones: apps/mobile/**, apps/watch/**", self.tool("settings").stdout)

    def test_lane_reasons_in_order(self):
        n = self.ticket()
        self.build(n)
        self.assertEqual(self.lane(n)["lane"], "owner")                                  # the lane is off
        self.assertIn("uat is owner-decides", self.lane(n)["reason"])
        self.lane_on()
        r = self.lane(n)
        self.assertEqual((r["lane"], r["verification"]["verified"]), ("agents", False))
        self.assertEqual(self.tool("lane", str(n)).stdout.splitlines()[0],
                         "agents: an agent can show every case (cases 1, 2), and it changes none of the owner's own areas")
        # The labels come first: owner-test, then uat-failed
        self.tool("issue", "label", str(n), "--add", "uat-failed", "--add", "owner-test")
        self.assertIn("owner-test", self.lane(n)["reason"])
        self.tool("issue", "label", str(n), "--remove", "owner-test", "--human")
        self.assertIn("uat-failed", self.lane(n)["reason"])
        # One of the owner's own areas, a file renamed out of one (by both names): the approval stays the owner's,
        # after a verifier's run. A prototype's commits, a plan with no case for an agent, or that doesn't say: owner.
        a = self.ticket("Screen fix")
        self.build(a, files={"apps/mobile/screen.txt": "changed\n"})
        r = self.lane(a)
        self.assertEqual((r["lane"], r["owner_cases"]), ("both", []))
        self.assertEqual(r["approval"],
                         "changes phones (apps/mobile/screen.txt), one of the owner's own areas (owner_test_paths)")
        b = self.ticket("Move the screen")
        self.build(b, files={}, rename=("apps/mobile/screen.txt", "src/screen.txt"))
        self.assertEqual(self.lane(b)["lane"], "both")
        self.assertIn("changes phones (apps/mobile/screen.txt", self.lane(b)["reason"])
        c = self.ticket("Kept prototype")
        self.build(c, msg=f"#{c}: spike: keep the prototype")
        self.assertEqual(self.lane(c)["lane"], "owner")
        self.assertIn("built from a prototype", self.lane(c)["reason"])
        d = self.ticket("New page")
        self.build(d, cases=["person (a new page layout)"])
        self.assertEqual((self.lane(d)["lane"], self.lane(d)["reason"]),
                         ("owner", "no case an agent can show: case 1 (person: a new page layout)"))
        e = self.ticket("No column")
        self.build(e, cases=None, lines=False)
        self.assertEqual(self.lane(e)["lane"], "owner")
        self.assertIn("no test cases with a `Where` column", self.lane(e)["reason"])
        f = self.ticket("No plan")
        self.build(f, plan=False)
        self.assertEqual(self.lane(f)["lane"], "owner")
        self.assertIn("no UAT plan", self.lane(f)["reason"])
        # A branch's own copy of the settings doesn't count: the lane reads main's
        g = self.ticket("Turn it off on the branch")
        self.build(g, files={"haam.config.json": json.dumps({**json.loads((self.proj / "haam.config.json").read_text()),
                                                             "owner_test_paths": {}})})
        self.assertEqual(self.lane(g)["lane"], "agents")
        # Every other value of uat: the owner's, as before
        for value in ("always", "bugs-skip", "owner-decides"):
            self.tool("settings", "--set", f"uat={value}", "--human")
            self.push_main(f"uat {value}")
            self.assertEqual(self.lane(g)["lane"], "owner", value)

    def test_handover_by_lane(self):
        self.lane_on()
        n = self.ticket()
        token = self.claim(n, "build", "Claude Code")
        branch, head = self.build(n, lines=False)
        p = self.tool("handover", str(n), "--claim", token, check=False)                 # the four lines first
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("Verified at", p.stderr)
        branch, head = self.build_again(n, branch)
        res = json.loads(self.tool("handover", str(n), "--claim", token, "--json").stdout)
        self.assertEqual((res["lane"], res["status"]), ("agents", "In Review"))
        iss = self.issue(n)
        self.assertEqual(iss["status"], "In Review")
        self.assertIn("verifying", iss["labels"])
        self.assertTrue(self.comments(n)[-1].startswith(f"🧪 Ready for verification · branch `{branch}` · head {head}"))
        # The owner's lane: UAT, as today, with the reason in the first line
        o = self.ticket("New page")
        t2 = self.claim(o, "build", "Claude Code")
        branch, head = self.build(o, cases=["person (a new page)"])
        res = json.loads(self.tool("handover", str(o), "--claim", t2, "--json").stdout)
        self.assertEqual((res["lane"], res["status"]), ("owner", "UAT"))
        self.assertEqual(self.issue(o)["status"], "UAT")
        self.assertNotIn("verifying", self.issue(o)["labels"])
        first = self.comments(o)[-1].splitlines()[0]
        self.assertEqual(first, "🧪 Ready for UAT · your test: no case an agent can show: case 1 (person: a new page) "
                                f"· branch `{branch}` · head {head}")
        self.assertIn("@octocat", self.comments(o)[-1])

    def build_again(self, n, branch):
        """The builder adds the plan's four lines (a docs commit on top)."""
        git(self.proj, "switch", "-q", branch)
        code_sha = subprocess.run(["git", "rev-parse", "HEAD~1"], cwd=self.proj, capture_output=True, text=True).stdout.strip()
        plan = self.proj / f"docs/uat/GH-{n}-change.md"
        plan.write_text(plan.read_text() + f"- **Verified at:** {code_sha}\n- **Risk:** medium: the export\n"
                        "- **Undo:** revert the commit\n")
        git(self.proj, "commit", "-qam", f"#{n}: plan lines")
        git(self.proj, "push", "-q", "origin", branch)
        git(self.proj, "switch", "-q", "main")
        return branch, self.tip(branch)

    def handed(self, title="Fix the export", **kw):
        n = self.ticket(title)
        token = self.claim(n, "build", "Claude Code")
        branch, head = self.build(n, **kw)
        self.tool("handover", str(n), "--claim", token)
        return n, token, branch, head

    def card(self, text="What changed: the export.\nRisk: low.\nChecked: the tests.\nNot checked: -.\nUndo: revert."):
        f = self.tmp / "card.md"
        f.write_text(text)
        return str(f)

    def verify(self, n, verdict, head, claim, check=True, cwd=None, **kw):
        args = ["verify-result", str(n), "--verdict", verdict, "--head", head, "--claim", claim, "--tool",
                kw.get("tool", "Codex, model-x")]
        if verdict != "needs-owner" or kw.get("card"):
            args += ["--body-file", self.card(kw.get("card") or "What changed: the export.\n- one\n- two")]
        if kw.get("reason"):
            args += ["--reason", kw["reason"]]
        return self.run_tool(*args, tool=self.installed_tool(), check=check, cwd=cwd)

    def test_a_release_tells_the_two_kinds_of_pass_apart(self):
        """K5: on the owner's ship, verified tickets join the release beside the ones the owner passed, listed apart,
        each kind in its own words in the release's table; a pulled-back ticket stays out."""
        self.lane_on()
        v, _, vbranch, vhead = self.handed("Fix the export")
        self.verify(v, "verified", vhead, self.claim(v))
        p = self.ticket("Fix the import", status="UAT")
        git(self.proj, "switch", "-q", "-c", f"{p}-import", "origin/main")
        (self.proj / "import.txt").write_text("fixed\n")
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", f"#{p}: fix")
        git(self.proj, "push", "-q", "-u", "origin", f"{p}-import")
        git(self.proj, "switch", "-q", "main")
        self.tool("checkout-pr", str(p))
        self.tool("checkout-pr", "--back")
        self.tool("publish", str(p), "--human")
        plan = self.tool("ship", "--all", "--plan").stdout
        self.assertIn(f"#{p}: Fix the import", plan)
        self.assertIn("Verified by agents, not passed by you", plan)
        self.assertIn(f"#{v}: Fix the export · verified {vhead[:8]}", plan)
        js = json.loads(self.tool("ship", "--all", "--plan", "--json").stdout)
        self.assertEqual({x["key"]: x["checked"] for x in js["in"]}, {f"#{v}": "verified", f"#{p}": "passed"})
        # Pulled back: it leaves the release
        self.tool("issue", "label", str(v), "--add", "owner-test")
        js = json.loads(self.tool("ship", "--all", "--plan", "--json").stdout)
        self.assertEqual([x["key"] for x in js["in"]], [f"#{p}"])
        self.tool("issue", "label", str(v), "--remove", "owner-test", "--human")
        res = self.tool("ship", "--all", "--human", "--wait", "0", check=False)
        rel = [x for x in self.gh()["prs"].values() if x["headRefName"].startswith("release/")]
        self.assertEqual(len(rel), 1, res.stdout + res.stderr)
        body = rel[0]["body"]
        self.assertIn(f"#{v}: Fix the export | `{vhead[:8]}` | Verified by agents (claim", body)
        self.assertIn(f"#{p}: Fix the import", body)
        self.assertIn("Tested and passed by @", body)
        # Switched off: ship ignores agent-verified
        self.tool("settings", "--set", "uat=owner-decides", "--human")

    def test_verify_result_marks_and_refusals(self):
        self.lane_on()
        n, build, branch, head = self.handed()
        # Only a ticket waiting for a verifier can be claimed for it
        o = self.ticket("Not handed over")
        self.assertIn("isn't waiting for a verifier", self.tool("issue", "claim", str(o), "--for", "verify",
                                                                check=False).stderr)
        v = self.claim(n)
        self.assertIn("build claim", self.verify(n, "verified", head, build, check=False).stderr)
        self.assertIn("No verify claim", self.verify(n, "verified", head, "abcdef", check=False).stderr)
        self.assertIn("isn't the tip", self.verify(n, "verified", "0" * 40, v, check=False).stderr)
        wt = self.tmp / "on-branch"
        git(self.proj, "worktree", "add", "-q", str(wt), branch)
        self.assertIn(f"has {branch} checked out", self.verify(n, "verified", head, v, check=False, cwd=wt).stderr)
        git(self.proj, "worktree", "remove", "--force", str(wt))
        before = {json.dumps(x, sort_keys=True) for x in self.gh().get("statuses", [])}
        self.verify(n, "verified", head, v)
        st = self.gh()
        new = [x for x in st.get("statuses", []) if json.dumps(x, sort_keys=True) not in before]
        self.assertEqual([(x["context"], x["state"], x["sha"]) for x in new], [("agent-verified", "success", head)])
        self.assertFalse(any(x["context"] == "uat" for x in st.get("statuses", [])))         # never the owner's pass
        iss = self.issue(n)
        self.assertEqual(iss["status"], "In Review")
        self.assertIn("verified-by-agents", iss["labels"])
        for lab in ("verifying", "uat-passed", "uat:skip", "claimed"):
            self.assertNotIn(lab, iss["labels"])
        verdict = next(b for b in self.comments(n) if b.startswith("🔎"))
        self.assertTrue(verdict.startswith(f"🔎 Verified by agents · branch `{branch}` · head {head} · claim {v} · "
                                           "Codex, model-x\n\nWhat changed"))
        self.assertTrue(self.comments(n)[-1].startswith(f"🔓 Claim released ({v})"))
        self.assertTrue(self.lane(n)["verification"]["verified"])
        # K4: a later push to docs/uat/ only still counts; a code change ends the verification
        git(self.proj, "switch", "-q", branch)
        plan_file = self.proj / f"docs/uat/GH-{n}-change.md"
        plan_file.write_text(plan_file.read_text() + "\nA note on the plan's wording.\n")
        git(self.proj, "commit", "-qam", "plan wording")
        git(self.proj, "push", "-q", "origin", branch)
        self.assertTrue(self.lane(n)["verification"]["verified"])
        self.assertIn("verified by agents at its head already",
                      self.tool("issue", "claim", str(n), "--for", "verify", check=False).stderr)
        (self.proj / "src/app.py").write_text("print('again')\n")
        git(self.proj, "commit", "-qam", "more code")
        git(self.proj, "push", "-q", "origin", branch)
        git(self.proj, "switch", "-q", "main")
        r = self.lane(n)
        self.assertEqual(r["lane"], "agents")
        self.assertFalse(r["verification"]["verified"])
        self.assertIn("moved on since the verified commit", r["verification"]["why"])
        self.claim(n)                                                       # /next offers it for verification again
        # The lane is the owner's: refused
        m, _, _, mhead = self.handed("Pulled back")
        mv = self.claim(m)
        self.tool("issue", "label", str(m), "--add", "owner-test")
        self.assertIn("lane is owner", self.verify(m, "verified", mhead, mv, check=False).stderr)

    def test_not_verified_rounds_then_needs_owner(self):
        self.lane_on()
        n, build, branch, head = self.handed()
        for round_ in (1, 2):
            v = self.claim(n)
            self.verify(n, "not-verified", head, v)
            iss = self.issue(n)
            self.assertEqual((iss["status"], iss["assignees"]), ("Ready", []))
            self.assertIn("verify-failed", iss["labels"])
            self.assertNotIn("verifying", iss["labels"])
            body = next(b for b in reversed(self.comments(n)) if b.startswith("🔎"))
            self.assertTrue(body.startswith("🔎 Not verified · branch"))
            self.assertIn("- [ ] one\n- [ ] two", body)
            self.tool("handover", str(n), "--branch", branch)                     # the rework comes back to a verifier
            self.assertNotIn("verify-failed", self.issue(n)["labels"])
        v = self.claim(n)
        p = self.verify(n, "verified", head, v, check=False)                      # after max_review_rounds (2)
        self.assertIn("needs-owner", p.stderr)
        self.verify(n, "needs-owner", head, v, reason="it keeps failing on the export")
        iss = self.issue(n)
        self.assertEqual(iss["status"], "UAT")
        self.assertIn("owner-test", iss["labels"])
        self.assertTrue(any(b.startswith("🔎 Needs your test: it keeps failing on the export · branch") for b in self.comments(n)))
        self.assertEqual(self.lane(n)["lane"], "owner")
        res = self.run_json("metrics", "--days", "30", tool=self.installed_tool())["verification"]
        self.assertEqual((res["handed_over"], res["not_verified"], res["needs_owner"]), (1, 2, [n]))

    def test_shadow_start_and_spot_check(self):
        self.lane_on(shadow=1)
        n, _, _, head = self.handed()
        v = self.claim(n)
        self.verify(n, "verified", head, v)
        self.assertEqual(self.issue(n)["status"], "UAT")                           # the owner still tests it
        self.assertIn("Shadow start: verified ticket 1 of 1", self.comments(n)[-2])
        self.assertTrue(self.lane(n)["verification"]["shadow"])
        # The tenth verified ticket is picked for a spot-check, by another model
        st = self.gh()
        for k in range(8):
            st["issues"][str(900 + k)] = dict(st["issues"][str(n)], labels=["verified-by-agents"], state="CLOSED")
        self.state.write_text(json.dumps(st))
        m, _, _, mhead = self.handed("Tenth")
        self.verify(m, "verified", mhead, self.claim(m))
        iss = self.issue(m)
        self.assertEqual(iss["status"], "In Review")                                # past the shadow start
        self.assertIn("spot-check", iss["labels"])
        v2 = self.claim(m, tool="Claude Code")
        self.assertIn("another model", self.verify(m, "verified", mhead, v2, check=False).stderr)
        self.verify(m, "verified", mhead, v2, tool="Claude Code, model-y")
        self.assertNotIn("spot-check", self.issue(m)["labels"])

    def test_pull_back_and_switching_off(self):
        self.lane_on()
        n, _, _, head = self.handed()
        self.verify(n, "verified", head, self.claim(n))
        self.assertEqual(self.lane(n)["lane"], "agents")
        p = self.tool("issue", "label", str(n), "--add", "verified-by-agents", check=False)
        self.assertIn("verify-result", p.stderr)                                    # only the verifier's tool adds it
        self.tool("issue", "label", str(n), "--add", "owner-test")                   # `test <ID> myself`
        iss = self.issue(n)
        self.assertEqual(iss["status"], "UAT")
        self.assertEqual(self.lane(n)["lane"], "owner")
        self.assertTrue(self.comments(n)[-1].startswith("↩️ Pulled back"))
        p = self.tool("issue", "label", str(n), "--remove", "owner-test", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("Only the owner removes owner-test", p.stderr)
        self.tool("issue", "label", str(n), "--remove", "owner-test", "--human")
        self.assertEqual(self.lane(n)["lane"], "agents")
        self.tool("settings", "--set", "uat=owner-decides", "--human")
        self.push_main("lane off")
        self.assertEqual(self.lane(n)["lane"], "owner")

    # ---- The lines that must hold (kit issue #24): what was missing after the first build of the lane

    def labels(self, n):
        return self.issue(n)["labels"]

    def shipping(self):
        """The tickets `ship --all --plan` would put in the next release."""
        out = self.tool("ship", "--all", "--plan", "--json", check=False).stdout
        return [x["key"] for x in (json.loads(out) if out.strip().startswith("{") else {}).get("in") or []]

    def test_rework_after_the_owners_failed_test_stays_the_owners_without_its_label(self):
        """The owner's failed test stays the owner's. The label uat-failed comes off when the rework is handed over
        for UAT again (`issue status <n> UAT`), so the lane reads the `❌ UAT failed` comment, not only the label."""
        self.lane_on()
        n = self.ticket()
        token = self.claim(n, "build", "Claude Code")
        branch, head = self.build(n)
        self.assertEqual(self.lane(n)["lane"], "agents")
        # The owner tested it (pulled back, or in the shadow start) and it failed: /test records it this way
        self.tool("issue", "comment", str(n), "--body", "❌ UAT failed\n- [ ] step 2: expected a total, saw 0")
        self.tool("issue", "label", str(n), "--add", "uat-failed")
        self.assertIn("uat-failed", self.lane(n)["reason"])
        # The rework is handed over for UAT again: the label goes
        self.tool("issue", "status", str(n), "UAT", "--claim", token)
        self.assertNotIn("uat-failed", self.labels(n))
        r = self.lane(n)
        self.assertEqual(r["lane"], "owner")
        self.assertIn("failed the owner's test", r["reason"])
        res = json.loads(self.tool("handover", str(n), "--claim", token, "--json").stdout)
        self.assertEqual((res["lane"], res["status"]), ("owner", "UAT"))
        self.assertNotIn("verifying", self.labels(n))
        # Rework after the verifier's own verdict is another matter: it goes back to a verifier
        m, _, mbranch, mhead = self.handed("Sent back by the verifier")
        self.verify(m, "not-verified", mhead, self.claim(m))
        self.assertIn("verify-failed", self.labels(m))
        self.assertEqual(self.lane(m)["lane"], "agents")
        res = json.loads(self.tool("handover", str(m), "--branch", mbranch, "--json").stdout)
        self.assertEqual((res["lane"], res["status"]), ("agents", "In Review"))

    def test_one_owner_ticket_makes_the_whole_branch_the_owners(self):
        """A branch shared by several tickets ships as one: a ticket the owner pulled back, or failed, makes every
        ticket on that branch the owner's, so a verification of the others can't ship its code."""
        self.lane_on()
        a, b = self.ticket("Fix the export"), self.ticket("Fix the import")
        ta = self.claim(a, "build", "Claude Code")
        tb = self.run_json("issue", "claim", str(b), "--for", "build", "--tool", "Claude Code", "--branch",
                           f"{a}-change", tool=self.installed_tool())["claim"]
        branch, head = self.build(a, also=[(f"#{b}: fix the import", {"src/import.py": "print('import')\n"})])
        self.assertEqual((self.lane(a)["lane"], self.lane(b)["lane"]), ("agents", "agents"))
        self.tool("handover", str(a), "--claim", ta)
        self.tool("handover", str(b), "--claim", tb)
        self.verify(a, "verified", head, self.claim(a))
        self.assertTrue(self.lane(a)["verification"]["verified"])
        self.assertEqual(self.shipping(), [f"#{a}"])
        self.tool("issue", "label", str(b), "--add", "owner-test")              # `test <b> myself`
        r = self.lane(a)
        self.assertEqual(r["lane"], "owner")
        self.assertEqual(r["reason"], f"shares its branch with #{b}, which is the owner's test (label owner-test)")
        self.assertEqual(self.shipping(), [])                                    # no release takes its code
        # The other ticket failed the owner's test: the same
        self.tool("issue", "label", str(b), "--remove", "owner-test", "--human")
        self.assertEqual(self.lane(a)["lane"], "agents")
        self.tool("issue", "comment", str(b), "--body", "❌ UAT failed\n- [ ] step 1")
        r = self.lane(a)
        self.assertEqual(r["lane"], "owner")
        self.assertIn(f"shares its branch with #{b}", r["reason"])
        self.assertIn("failed the owner's test", r["reason"])
        # A ticket of the branch that is closed (shipped earlier, or cancelled) holds nothing back
        st = self.gh()
        st["issues"][str(b)]["state"] = "CLOSED"
        self.state.write_text(json.dumps(st))
        self.assertEqual(self.lane(a)["lane"], "agents")

    def test_switched_off_ship_ignores_the_agents_marks_and_no_verdict_is_the_owners_pass(self):
        """K6's last line, and the first line that must hold: with the lane off, `ship` takes no verified ticket; and
        no verdict of a verifier ever writes the owner's marks (`uat`, `uat-passed`, `uat:skip`)."""
        self.lane_on()
        n, _, _, head = self.handed()
        self.verify(n, "verified", head, self.claim(n))
        m, _, _, mhead = self.handed("Sent back")
        self.verify(m, "not-verified", mhead, self.claim(m))
        o, _, _, ohead = self.handed("Needs the owner")
        self.verify(o, "needs-owner", ohead, self.claim(o), reason="a person must look at it")
        st = self.gh()
        self.assertEqual({x["context"] for x in st.get("statuses", [])}, {"agent-verified"})
        for k in (n, m, o):
            for lab in ("uat-passed", "uat:skip"):
                self.assertNotIn(lab, self.labels(k))
        self.assertEqual(list((st.get("prs") or {}).values()), [])                    # and nothing was opened or merged
        js = json.loads(self.tool("ship", "--all", "--plan", "--json").stdout)
        self.assertEqual({x["key"]: x["checked"] for x in js["in"]}, {f"#{n}": "verified"})
        self.tool("settings", "--set", "uat=owner-decides", "--human")
        self.push_main("lane off")
        self.assertEqual(self.lane(n)["lane"], "owner")
        self.assertEqual(self.shipping(), [])
        self.assertIn("Nothing has passed", self.tool("ship", "--all", "--plan", check=False).stdout)

    # ---- By case (the owner's word of 20 Nov 2026): an agent runs every case a test run or a simulator can show

    SIM = "the phone simulator, API 35 image"

    def statuses(self):
        return [(x["context"], x["state"]) for x in self.gh().get("statuses", [])]

    def test_the_lane_goes_by_case(self):
        self.lane_on()
        a = self.ticket("Every case in a test run or a simulator")
        self.build(a, cases=["test", "simulator (API 35 image)", "tests", "emulator"])
        r = self.lane(a)
        self.assertEqual((r["lane"], [c["where"] for c in r["agent_cases"]], r["owner_cases"]),
                         ("agents", ["test", "simulator", "test", "simulator"], []))
        b = self.ticket("Some cases need a real phone or a person")
        self.build(b, cases=["test", "simulator", "device (a chip read)", "person (new wording)", "phone"])
        r = self.lane(b)
        self.assertEqual((r["lane"], [c["n"] for c in r["agent_cases"]], [c["n"] for c in r["owner_cases"]]),
                         ("both", ["1", "2"], ["3", "4", "5"]))
        self.assertEqual(r["reason"], "a verifier runs cases 1, 2; cases 3 (device: a chip read), 4 (person: new "
                                      "wording), 5 (device) are the owner's")
        self.assertTrue(self.tool("lane", str(b)).stdout.startswith("agents, then owner: a verifier runs cases 1, 2"))
        c = self.ticket("Nothing an agent can show")
        self.build(c, cases=["device", "person"])
        self.assertEqual((self.lane(c)["lane"], self.lane(c)["reason"]),
                         ("owner", "no case an agent can show: cases 1 (device), 2 (person)"))
        # A cell that doesn't say one of the four words is the owner's: nothing is given to an agent by a guess
        d = self.ticket("A cell that says something else")
        self.build(d, cases=["test", "anywhere", "<test | simulator | device | person>", ""])
        r = self.lane(d)
        self.assertEqual((r["lane"], [c["n"] for c in r["agent_cases"]], [c["n"] for c in r["owner_cases"]]),
                         ("both", ["1"], ["2", "3", "4"]))
        self.assertIn("2 (the plan doesn't say where)", r["reason"])
        # One of the owner's own areas: an agent still runs every case it can, and the approval stays the owner's
        e = self.ticket("In one of the owner's own areas")
        self.build(e, files={"apps/mobile/screen.txt": "fixed\n"}, cases=["test", "simulator"])
        r = self.lane(e)
        self.assertEqual((r["lane"], [c["n"] for c in r["agent_cases"]], r["owner_cases"]), ("both", ["1", "2"], []))
        self.assertEqual(r["reason"], "a verifier runs cases 1, 2; the approval is the owner's: it changes phones "
                                      "(apps/mobile/screen.txt), one of the owner's own areas (owner_test_paths)")

    def test_a_partly_verified_ticket_sends_only_its_other_cases_to_the_owner(self):
        self.lane_on()
        n, _, branch, head = self.handed("Fix the scan screen", cases=["test", "simulator", "device (a chip read)"])
        iss = self.issue(n)
        self.assertEqual(iss["status"], "In Review")                                   # a verifier first
        self.assertIn("verifying", iss["labels"])
        self.assertIn("Lane: agents, then the owner. A verifier runs cases 1 (test), 2 (simulator). For the owner "
                      "afterwards: case 3 (device: a chip read).", self.comments(n)[-1])
        v = self.claim(n)
        p = self.verify(n, "verified", head, v, check=False)                           # the simulator's case, confirmed
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("--simulator", p.stderr)
        res = json.loads(self.run_tool("verify-result", str(n), "--verdict", "verified", "--head", head, "--claim", v,
                                       "--tool", "Codex, model-x", "--simulator", self.SIM, "--body-file", self.card(),
                                       "--json", tool=self.installed_tool()).stdout)
        self.assertEqual((res["verdict"], res["status"], res["agent_cases"], res["owner_cases"]),
                         ("partly-verified", "UAT", ["1", "2"], ["3"]))
        record = next(b for b in self.comments(n) if b.startswith("🔎"))
        self.assertTrue(record.startswith(
            f"🔎 Partly verified by agents · branch `{branch}` · head {head} · claim {v} · Codex, model-x\n\n"
            "Verified by an agent: cases 1 (test), 2 (simulator).\nFor the owner: case 3 (device: a chip read). "
            "The verified cases aren't asked again.\n\n"
            f"Simulator: case 2 ran in {self.SIM}, not on a device.\n\nWhat changed"))
        self.assertIn('<!-- haam-verify {"agent": ["1", "2"], "owner": ["3"], "approval": ""} -->', record)
        self.assertIn("@octocat", record)
        iss = self.issue(n)
        self.assertEqual(iss["status"], "UAT")                                         # the owner's part waits there
        self.assertIn("partly-verified", iss["labels"])
        for lab in ("verifying", "verified-by-agents", "uat-passed", "uat:skip", "claimed"):
            self.assertNotIn(lab, iss["labels"])
        self.assertEqual(self.statuses(), [("agent-verified", "pending")])              # never a pass, never `uat`
        st = self.lane(n)["verification"]
        self.assertEqual((st["verified"], st["partly"], st["agent_cases"], st["owner_cases"]),
                         (False, True, ["1", "2"], ["3"]))
        p = self.tool("issue", "label", str(n), "--add", "partly-verified", check=False)
        self.assertIn("verify-result", p.stderr)                                       # only the verifier's tool
        # `ship` takes nothing on an agent's partial run: it says what is still the owner's
        self.assertEqual(self.shipping(), [])
        self.assertIn(f"Left out: #{n}: partly verified by agents (claim {v}); still yours to test: case 3",
                      self.tool("ship", "--all", "--plan").stdout)
        self.assertIn("is partly verified by agents at its head already",
                      self.tool("issue", "claim", str(n), "--for", "verify", check=False).stderr)
        # The owner tests their case and passes: the ticket ships on their pass, and the release says who checked what
        self.tool("checkout-pr", str(n))
        self.tool("checkout-pr", "--back")
        self.tool("publish", str(n), "--human")
        self.assertIn(f"· #{n}: cases 1, 2 verified by agents (claim {v}), the rest by you",
                      self.tool("ship", "--all", "--plan").stdout)
        js = json.loads(self.tool("ship", "--all", "--plan", "--json").stdout)
        self.assertEqual([(x["key"], x["checked"], x["partly_verified"][f"#{n}"]["agent"]) for x in js["in"]],
                         [(f"#{n}", "passed", ["1", "2"])])
        self.tool("ship", "--all", "--human", "--wait", "0", check=False)
        rel = [x for x in self.gh()["prs"].values() if x["headRefName"].startswith("release/")]
        self.assertEqual(len(rel), 1)
        self.assertRegex(rel[0]["body"], rf"#{n}: Fix the scan screen \| `{head[:8]}` \| Tested and passed by @\S+ on \S+ "
                                         rf"\(their part: case 3\); cases 1, 2 verified by agents \(claim {v}\) on ")

    def test_a_later_push_ends_a_partial_verification_too(self):
        self.lane_on()
        n, _, branch, head = self.handed(cases=["test", "device"])
        self.verify(n, "verified", head, self.claim(n))
        self.assertTrue(self.lane(n)["verification"]["partly"])
        git(self.proj, "switch", "-q", branch)
        (self.proj / "src/app.py").write_text("print('again')\n")
        git(self.proj, "commit", "-qam", "more code")
        git(self.proj, "push", "-q", "origin", branch)
        git(self.proj, "switch", "-q", "main")
        st = self.lane(n)["verification"]
        self.assertFalse(st["partly"])
        self.assertIn("moved on since the partly verified commit", st["why"])
        self.claim(n)                                                       # /next offers it for verification again

    def test_an_owners_area_keeps_their_approval_and_a_verifier_can_hand_a_case_over(self):
        self.lane_on()
        n, _, _, head = self.handed("Fix the screen's total", files={"apps/mobile/screen.txt": "fixed\n"})
        self.assertEqual(self.issue(n)["status"], "In Review")              # a verifier runs what can be run
        v = self.claim(n)
        self.verify(n, "verified", head, v)
        record = next(b for b in self.comments(n) if b.startswith("🔎"))
        self.assertIn("Verified by an agent: cases 1 (test), 2 (test).\nFor the owner: their own approval (it changes "
                      "phones (apps/mobile/screen.txt), one of the owner's own areas (owner_test_paths)).", record)
        self.assertEqual(self.issue(n)["status"], "UAT")
        self.assertNotIn("verified-by-agents", self.labels(n))
        self.assertEqual(self.statuses(), [("agent-verified", "pending")])
        self.assertEqual(self.shipping(), [])                               # only the owner's own pass ships it
        self.assertIn(f"Left out: #{n}: partly verified by agents (claim {v}); still yours to test: your own approval",
                      self.tool("ship", "--all", "--plan").stdout)
        # A case the plan gave to an agent turns out to need a real device: the verifier hands it over, with the reason
        m, _, _, mhead = self.handed("Fix the export")
        mv = self.claim(m)
        more = ["--tool", "Codex, model-x", "--body-file", self.card()]
        run = lambda *a: self.run_tool("verify-result", str(m), "--verdict", "verified", "--head", mhead, "--claim", mv,
                                       *more, *a, tool=self.installed_tool(), check=False)
        self.assertIn("--reason is required", run("--owner-cases", "2").stderr)
        self.assertIn("isn't a case the plan gives to an agent", run("--owner-cases", "9", "--reason", "x").stderr)
        self.assertIn("needs-owner", run("--owner-cases", "1,2", "--reason", "x").stderr)
        self.assertEqual(run("--owner-cases", "2", "--reason", "it needs a real camera").returncode, 0)
        record = next(b for b in self.comments(m) if b.startswith("🔎"))
        self.assertIn("Verified by an agent: case 1 (test).\nFor the owner: case 2 (the verifier: it needs a real "
                      "camera).", record)
        self.assertEqual((self.issue(m)["status"], "partly-verified" in self.labels(m)), ("UAT", True))

    # ---- 1.24.0: the owner's answers on the by-case lane, and team mode

    def as_login(self, login):
        st = self.gh()
        st["me"] = login
        self.state.write_text(json.dumps(st))

    def rework(self, branch):
        """The builder's fix on its branch, with the plan's Verified at line moved to the new code commit."""
        git(self.proj, "switch", "-q", branch)
        (self.proj / "src/app.py").write_text("print('fixed again')\n")
        git(self.proj, "commit", "-qam", "fix the chip read")
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.proj, capture_output=True, text=True).stdout.strip()
        plan = next((self.proj / "docs/uat").glob("GH-*-change.md"))
        plan.write_text(re.sub(r"(?m)^- \*\*Verified at:\*\* \S+", f"- **Verified at:** {sha}", plan.read_text()))
        git(self.proj, "commit", "-qam", "UAT plan: verified at the fix")
        git(self.proj, "push", "-q", "origin", branch)
        git(self.proj, "switch", "-q", "main")
        return self.tip(branch)

    def test_a_failed_part_goes_back_through_the_verifier(self):
        """The owner fails their part of a partly verified ticket: the fix changes what the agent's cases ran on, so
        the rework goes to a verifier again, and then only the owner's part comes back to them."""
        self.lane_on()
        n, token, branch, head = self.handed("Fix the scan screen", cases=["test", "device"])
        self.verify(n, "verified", head, self.claim(n))
        self.tool("issue", "comment", str(n), "--body", "❌ UAT failed\n- [ ] case 2: the chip read hangs")
        self.tool("issue", "label", str(n), "--add", "uat-failed")
        r = self.lane(n)
        self.assertEqual((r["lane"], [c["n"] for c in r["owner_cases"]]), ("both", ["2"]))
        new = self.rework(branch)
        res = json.loads(self.tool("handover", str(n), "--claim", token, "--json").stdout)
        self.assertEqual((res["lane"], res["status"], res["owner_cases"]), ("both", "In Review", ["2"]))
        self.assertIn("verifying", self.labels(n))
        self.assertNotIn("uat-failed", self.labels(n))
        self.verify(n, "verified", new, self.claim(n))                          # the agent's case, run again
        self.assertEqual((self.issue(n)["status"], self.lane(n)["verification"]["partly"]), ("UAT", True))
        # It fails their part again: still a verifier first
        self.tool("issue", "comment", str(n), "--body", "❌ UAT failed\n- [ ] case 2: still hangs")
        self.assertEqual(self.lane(n)["lane"], "both")
        # A whole test of theirs that failed is another matter: rework after it stays theirs
        self.tool("issue", "label", str(n), "--add", "owner-test")
        self.tool("issue", "comment", str(n), "--body", "❌ UAT failed\n- [ ] case 1: wrong total")
        self.tool("issue", "label", str(n), "--remove", "owner-test", "--human")
        r = self.lane(n)
        self.assertEqual(r["lane"], "owner")
        self.assertIn("failed the owner's test", r["reason"])

    def test_partly_verified_tickets_count_for_the_shadow_start_and_the_spot_checks(self):
        self.lane_on(shadow=1)
        n, _, _, head = self.handed("Fix the scan screen", cases=["test", "device"])
        self.verify(n, "verified", head, self.claim(n))
        record = next(b for b in self.comments(n) if b.startswith("🔎"))
        self.assertIn("Shadow start: verified ticket 1 of 1. The owner tests the verified cases too", record)
        st = self.lane(n)["verification"]
        self.assertEqual((st["partly"], st["shadow"]), (True, True))
        m, _, _, mhead = self.handed("Fix the export")                          # the partial one counted: 2 of 1
        self.verify(m, "verified", mhead, self.claim(m))
        self.assertEqual(self.issue(m)["status"], "In Review")
        st = self.gh()
        for k in range(7):
            st["issues"][str(900 + k)] = dict(st["issues"][str(n)], labels=["partly-verified"], state="CLOSED")
        self.state.write_text(json.dumps(st))
        o, _, _, ohead = self.handed("Tenth", cases=["test", "person"])          # the tenth, a partial one
        self.verify(o, "verified", ohead, self.claim(o))
        iss = self.issue(o)
        self.assertEqual(iss["status"], "UAT")
        self.assertTrue({"partly-verified", "spot-check"} <= set(iss["labels"]))
        self.assertIn("Spot-check: every 10th verified ticket",
                      next(b for b in self.comments(o) if b.startswith("🔎 Partly")))
        v2 = self.claim(o, tool="Claude Code")
        self.assertIn("another model", self.verify(o, "verified", ohead, v2, check=False).stderr)
        self.verify(o, "verified", ohead, v2, tool="Claude Code, model-y")
        self.assertNotIn("spot-check", self.labels(o))
        self.assertIn("partly-verified", self.labels(o))

    def test_in_team_mode_a_persons_part_is_the_team_members(self):
        self.lane_on(0, "--set", "team_github=alice,bob", "--set", "mode=team")
        self.as_login("alice")                                                  # alice's chat builds and hands over
        n, _, _, head = self.handed("Fix the scan screen", cases=["test", "device"])
        self.verify(n, "verified", head, self.claim(n))
        record = next(b for b in self.comments(n) if b.startswith("🔎 Partly"))
        self.assertTrue(record.endswith("@alice"))
        # The verifier asks for a person's test: the team member's, so no owner-test, and the lane keeps it a person's
        m, token, branch, mhead = self.handed("Needs a person")
        self.verify(m, "needs-owner", mhead, self.claim(m), reason="a person must look at the layout")
        iss = self.issue(m)
        self.assertEqual(iss["status"], "UAT")
        self.assertNotIn("owner-test", iss["labels"])
        self.assertTrue(next(b for b in self.comments(m) if b.startswith("🔎 Needs")).endswith("@alice"))
        r = self.lane(m)
        self.assertEqual(r["lane"], "owner")
        self.assertIn("the verifier asked for a person's test", r["reason"])
        res = json.loads(self.tool("handover", str(m), "--claim", token, "--json").stdout)
        self.assertEqual((res["lane"], res["status"]), ("owner", "UAT"))
        self.assertTrue(self.comments(m)[-1].endswith("@alice"))
        # owner-test stays the owner's own test: the hand-over asks the owner
        o = self.ticket("The owner's own test")
        otoken = self.claim(o, "build", "Claude Code")
        self.build(o)
        self.tool("issue", "label", str(o), "--add", "owner-test")
        self.tool("handover", str(o), "--claim", otoken)
        self.assertTrue(self.comments(o)[-1].endswith("@octocat"))


def git_status(cwd):
    return subprocess.run(["git", "status", "--porcelain"], cwd=cwd, capture_output=True, text=True).stdout


if __name__ == "__main__":
    unittest.main()
