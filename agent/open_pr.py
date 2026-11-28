#!/usr/bin/env python3
"""Open a pull request that proposes a plan. The agent proposes; a human merges.

  python agent/open_pr.py plans/<run_id>

What this is allowed to do (each limit is checked by a test in agent/tests/test_open_pr.py):
  - add plans/<run_id>/plan.json and plan.md, plus (only if the plan proposes new fields) the generated field and
    permission-set metadata from new_fields.py, all as NEW files on a new branch plan/<run_id>
  - push that branch (never --force) and open a PR against main
  With `auth` (a GitHub App token, see gh_auth.py) every remote operation uses that token and nothing of the
  owner's: not their keychain, ssh keys or stored gh login.
  It never merges, never edits an existing file, never touches the user's checked-out branch or working tree:
  the commit is made in a throwaway `git worktree` cut from origin/main.

Merging the PR is the human approval that a later step (execute) will require.
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import new_fields  # noqa: E402

RUN_ID = re.compile(r"^[0-9a-f]{12}$")
FILES = ("plan.json", "plan.md")


class OpenPrError(RuntimeError):
    pass


def _run(cmd, cwd, env=None, redact=lambda s: s):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise OpenPrError(redact(f"{' '.join(cmd[:3])} failed: {(r.stderr or r.stdout).strip()[:400]}"))
    return r.stdout


def _ref(path: str) -> str:
    """force-app/.../objects/Account/fields/X__c.field-meta.xml -> Account.X__c"""
    parts = path.split("/")
    return f"{parts[-3]}.{parts[-1].replace('.field-meta.xml', '')}"


def resolve_auth(as_me: bool, repo_root):
    """The agent's GitHub identity. Fails closed: without the App configured it refuses, unless the caller
    explicitly chose their own login with --as-me. Returns (auth or None, identity string for the audit log)."""
    if as_me:
        return None, "owner's own gh/git login (--as-me)"
    import gh_auth
    origin = _run(["git", "remote", "get-url", "origin"], str(repo_root)).strip()
    try:
        auth = gh_auth.load(origin)
    except gh_auth.AuthError as e:
        raise OpenPrError(str(e)) from e
    return auth, f"{auth.identity}, token expires {auth.expires_at}"


def build_body(plan: dict, run_id: str, eval_summary: str | None = None, generated: list | None = None,
               skipped: list | None = None) -> str:
    nh = plan.get("needs_human", [])
    meta = plan.get("meta", {})
    lines = [
        f"Proposed onboarding plan from run `{run_id}`. **Read-only: nothing has been written to any org.**",
        "",
        f"- Model: `{meta.get('model')}` | tool calls: {meta.get('tool_calls')} | tokens in/out: {meta.get('input_tokens')}/{meta.get('output_tokens')}",
        f"- Mappings: {len(plan.get('mappings', []))} | duplicates of existing accounts: {len(plan.get('dedupe_matches', []))} | "
        f"proposed new fields: {len(plan.get('proposed_new_fields', []))} | data-quality entries: {len(plan.get('data_quality_issues', []))}",
        f"- **Needs a human: {len(nh)}** (confidence below {plan.get('low_confidence_threshold')}, no target field, or flagged)",
    ]
    if eval_summary:
        lines += ["", "### Eval against ground truth", "", "```", eval_summary.strip(), "```"]
    if generated or skipped:
        lines += ["", "### New fields", ""]
        if generated:
            lines += ["This PR includes generated metadata for the fields below (field definitions plus a permission set "
                      "with field-level security only). **Merging deploys them to production** through `deploy.yml`; "
                      "to approve the mappings but not a field, remove its file from this PR first.", ""]
            lines += [f"- `{g}`" for g in generated]
        if skipped:
            lines += ["", "Proposed by the agent but **not generated** (no metadata in this PR):"]
            lines += [f"- `{s['field']}`: {s['why']}" for s in skipped]
    lines += ["", "### Needs a human", ""]
    lines += [f"- **{n['kind']}** `{n['ref']}`: {n['why']}" for n in nh[:20]] or ["None."]
    if len(nh) > 20:
        lines.append(f"- ... and {len(nh) - 20} more in `plan.json`")
    lines += ["", "Full plan: `plans/%s/plan.md`." % run_id, "",
              "**Merging this PR approves the plan.** The load step refuses a plan that is not on `main`.",
              "", "🤖 Opened by the planning agent (`agent/open_pr.py`). It cannot merge."]
    return "\n".join(lines)


def open_plan_pr(run_dir, repo_root, base="main", run=_run, eval_summary=None, auth=None) -> str:
    """Returns the PR URL. `run(cmd, cwd, env)` runs gh and is injectable so tests can fake it while using real git.
    `auth` (gh_auth.Auth) makes every remote operation use the App token; without it, the caller's own git/gh login is used."""
    run_dir, repo_root = Path(run_dir).resolve(), Path(repo_root).resolve()
    run_id = run_dir.name
    if not RUN_ID.match(run_id):
        raise OpenPrError(f"run id {run_id!r} must be 12 hex characters")
    if run_dir.parent != (repo_root / "plans").resolve():
        raise OpenPrError("run directory must be plans/<run_id> inside the repository")
    for f in FILES:
        if not (run_dir / f).is_file():
            raise OpenPrError(f"{run_dir / f} not found")
    plan = json.loads((run_dir / "plan.json").read_text())
    branch = f"plan/{run_id}"

    env = auth.env if auth else None
    redact = auth.redact if auth else (lambda s: s)
    git = lambda cmd, cwd: _run(cmd, cwd, env, redact)  # noqa: E731
    remote = auth.remote if auth else "origin"
    start = "FETCH_HEAD" if auth else f"origin/{base}"
    git(["git", "fetch", "-q", remote, base], repo_root)
    if git(["git", "ls-remote", "--heads", remote, branch], repo_root).strip():
        raise OpenPrError(f"branch {branch} already exists on the remote; refusing to overwrite it")
    tmp = Path(tempfile.mkdtemp(prefix="plan-pr-"))
    wt = tmp / "wt"
    created = False  # only clean up what this call made; never delete a pre-existing local branch
    try:
        git(["git", "worktree", "add", "-q", "-b", branch, str(wt), start], repo_root)
        created = True
        dest = wt / "plans" / run_id
        dest.mkdir(parents=True)
        for f in FILES:
            shutil.copy2(run_dir / f, dest / f)
        generated, skipped = new_fields.build(plan, run_id, wt)  # judged against main, not the caller's checkout
        for rel, text in generated.items():
            path = wt / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        paths = [f"plans/{run_id}/plan.json", f"plans/{run_id}/plan.md", *generated]
        git(["git", "add", "--", *paths], wt)
        staged = sorted(git(["git", "diff", "--cached", "--name-status"], wt).split("\n"))
        expected = sorted([*(f"A\t{p}" for p in paths), ""])
        if staged != expected:  # belt and braces: nothing else may ride along
            raise OpenPrError(f"unexpected staged changes: {staged}")
        git(["git", "-c", "user.name=planning-agent", "-c", "user.email=planning-agent@users.noreply.github.com",
              "commit", "-q", "-m", f"Plan {run_id}: proposed onboarding mapping and dedupe",
              "-m", "Proposed by the read-only planning agent. Merging approves the plan."], wt)
        git(["git", "push", "-q", *([remote] if auth else ["-u", "origin"]), branch], wt)  # never --force
        gh = ["gh", "pr", "create", *(["--repo", auth.repo] if auth else []), "--base", base, "--head", branch,
              "--title", f"Plan {run_id}: acquisition onboarding mapping and dedupe",
              "--body", build_body(plan, run_id, eval_summary, [_ref(g) for g in generated if g.endswith(".field-meta.xml")], skipped)]
        out = run(gh, str(repo_root), env)
        url = next((w for w in out.split() if w.startswith("https://")), out.strip())
        return url
    finally:
        if created:
            subprocess.run(["git", "worktree", "remove", "--force", str(wt)], cwd=repo_root, capture_output=True)
            subprocess.run(["git", "branch", "-D", branch], cwd=repo_root, capture_output=True)  # local copy only
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    args = sys.argv[1:]
    as_me = "--as-me" in args
    args = [a for a in args if a != "--as-me"]
    if len(args) != 1:
        sys.exit("usage: python agent/open_pr.py plans/<run_id> [--as-me]")
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from eval_plan import summarize

    plan = json.loads((Path(args[0]) / "plan.json").read_text())
    text, passed = summarize(plan, str(root / "agent" / "data" / "truth" / "truth.json"))
    print(text)
    if not passed:
        sys.exit("plan fails the eval; not opening a PR. Use plan.py --open-pr-anyway to override.")
    try:
        auth, identity = resolve_auth(as_me, root)
        print(f"acting as: {identity}")
        print(open_plan_pr(args[0], root, eval_summary=text, auth=auth))
    except OpenPrError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
