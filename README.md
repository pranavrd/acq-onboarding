# acq-onboarding

Salesforce DevOps portfolio project: a gated release pipeline plus a read-only onboarding agent for moving an acquired company's accounts, contacts and cases into a Customer Success org.

Full plan: `../05-salesforce/14-acq-onboarding-roadmap.md`. Schedule: `../05-salesforce/15-technical-round-60min-5-day-plan.md`.

Architecture diagrams (end to end, the plan, CI and release, the load): see [ARCHITECTURE.md](ARCHITECTURE.md).

## Status (Day 1, Nov 24)
- [x] SFDX project skeleton, scratch org definition
- [x] `External_Id__c`, `Source_System__c` (Account, Contact, Case), `Source_Priority__c` (Case)
- [x] Permission set `Acquisition_Onboarding` (field access only)
- [x] `CasePriorityNormalizer`, `CaseSourceTrigger`, tests
- [x] Deployed to a scratch org; 6/6 tests pass; org-wide coverage 100% (Nov 24)
- [x] Second deploy reports "No changes to deploy" (idempotent, Nov 25)

## Day 2 (Nov 25)
- [x] `scripts/compliance_gate.py` (tested locally and in CI)
- [x] `scripts/check_coverage.py` (tested in CI)
- [x] `.github/workflows/pr.yml`: JWT login, scratch org, deploy, Apex tests, coverage gate, Code Analyzer all green in CI
- [x] `.github/workflows/deploy.yml`: JWT login to prod, check-only validate, quick deploy green in CI
- [x] JWT via External Client Apps in both orgs, GitHub secrets set
- [x] Repo on GitHub; ruleset on `main` requires a PR and the `validate` check
- [x] Clean PR went green and merged
- [x] `ModifyAllData` PR failed at the compliance gate, merge blocked, then closed

## Day 3 (Nov 26)
- [x] `agent/data/generate.py`: deterministic synthetic exports (500 accounts, 1,000 contacts, 800 cases) with seeded duplicates, bad rows, an unmappable column and messy tiers; ground truth kept out of the agent's reach in `agent/data/truth/`
- [x] `agent/audit.py`: append-only SQLite audit log; UPDATE and DELETE blocked by triggers
- [x] `agent/tools.py`: read-only CSV tools, fuzzy matcher (24/25 seeded duplicates, 0 false positives), plan validation, "needs human" computed in code
- [x] `agent/mcp_bridge.py`: pinned `@salesforce/mcp@0.30.15`, one named org, `data,orgs` toolsets, allowlist of one tool (`run_soql_query`); org, directory and Tooling API arguments are set in code and hidden from the model
- [x] `agent/plan.py`: Messages API loop; every call allowlisted, SELECT-only SOQL, audited; writes `plans/<run_id>/plan.json` + `plan.md`
- [x] Offline tests pass (count under Day 4), no API key or network needed; run in CI
- [x] MCP bridge verified live against `dev-scratch`: read-only SOQL works, `DELETE` is denied and audited, 50 Core accounts present
- [x] Live run against `dev-scratch` (Nov 26): Sonnet 5.5, 13 tool calls, 68.5k/7.6k tokens (about $0.21). Dedupe 24/24 correct, 0 wrong, missed 1 seeded duplicate. First version named only 2 of 69 seeded bad rows (it could only sample), and guessed an `On Hold` case status the org does not have
- [x] Fixes from that run: `profile_quality` tool (exact counts and ids, verified against ground truth), picklist-value query hint, structured `count`/`row_ids` on data-quality entries
- [x] Re-run after the fixes (run `0e37ac3f75ca`, about $0.22): mappings 23/23, dedupe precision 100% / recall 96%, data-quality counts 8/8 exact
- [x] Golden-mapping eval (`agent/eval_plan.py`, `agent/evals/golden_mapping.json`): scores a plan against all 23 export columns and the seeded ground truth. Gates: mapping accuracy >= 90%, zero *confident* wrong mappings, dedupe precision >= 95% and recall >= 90%, every data-quality kind exact. Two real plans are kept as fixtures (a baseline that passes, the first weak run that fails); 12 tests mutate them to prove each gate trips
- [x] Live eval in CI (green on PR #11 on Nov 28 after fixing the federation subject: mappings 23/23, dedupe 100%/96% missing `ACQ-A-00021`, data quality 8/8, PASS, 69.6k/9.0k tokens; locally 15 tool calls, 48.9k/8.6k): the `validate` job now runs the real agent against the CI scratch org and scores the plan with `eval_plan.py` when a PR touches the agent, the eval, the generator, `requirements.txt` or `force-app/`; it runs last (cheapest gates first), writes the report to the job summary and uploads the plan and audit log. Authenticates by workload identity federation, no stored key (setup under 'Live eval in CI' below); if the repo variables are missing the job fails with a message rather than skipping. Offline gate-logic tests still run on every PR
- [x] Plan opened as a PR by the agent (`agent/open_pr.py`, `python agent/plan.py --org dev-scratch --open-pr`). Tested against real git (bare remote) and run live once (PR #5, from plan `0e37ac3f75ca`): exactly 2 files, author `planning-agent`, eval report in the body, merge blocked until `validate` passes, checkout untouched, no leftover branch or worktree. Limits, each covered by a test: adds exactly `plans/<run_id>/plan.json` and `plan.md` on a new `plan/<run_id>` branch, built in a throwaway `git worktree` so the developer's checkout is never touched; never force-pushes, never overwrites an existing remote branch, never merges (merging the PR is the human approval). A plan that fails the eval is not proposed unless `--open-pr-anyway`.
- [x] Plan PR carries new-field metadata (unit-tested; the files generated from a real live plan, `Account.Legacy_Health_Score__c`, passed a check-only deploy to `dev-scratch`; no PR opened with them yet): `agent/new_fields.py` turns `proposed_new_fields` into field XML and a field-level-security permission set from fixed templates (the model never writes XML). Allowlisted types (Text, Number, Checkbox, Date, DateTime, Email, Phone, Url) and objects (Account, Contact, Case), max 5 per plan; anything else, or a field already on `main`, is skipped and listed in the PR body. New files only. **Merging such a PR deploys the fields to production through `deploy.yml`.** The load step does not load into new fields yet: a plan that maps a column to one is still refused (fail-closed)
- [x] Safer GitHub credential (used against real GitHub on Nov 28: the App opened PR #12 from a fresh plan, authored by `acq-onboarding-planner[bot]`, closed unmerged as a test; the ruleset blocked its merge without approval): `agent/gh_auth.py` mints a one-hour GitHub App installation token limited to this repo with `contents:write` + `pull_requests:write`, checks that GitHub did not grant more, and runs git and gh with only that token (not the owner's keychain, ssh key, global git config or stored `gh` login). `--open-pr` now refuses without it unless you pass `--as-me`. Setup is below. It does not stop the agent merging: see the ruleset note

Run: `python3 -m venv agent/.venv && agent/.venv/bin/pip install -r agent/requirements.txt`, log in once with `ant auth login` (or put `ANTHROPIC_API_KEY` in `.env`; the SDK uses either), then
`agent/.venv/bin/python agent/plan.py --org dev-scratch`.

## Day 4 (Nov 27): the load step
Decisions are in `DECISIONS.md`. Re-planned after `Customer_Tier__c` existed (new plan `6a34d427a9a4`, PR #8, eval PASS, tier -> `Customer_Tier__c` at 0.95); the old plan dropped tier.
- [x] `agent/load_rules.py`: pure transform. Fail-closed: a plan that maps a column to a field the executor has no rule for is refused. Every row ends up loaded, merged into Core, or rejected with a reason; no loaded row can point at a rejected parent (tested against the seeded data)
- [x] `agent/execute.py`: dry run by default, `--apply` to write. Gates before any write: plan is on `origin/main` and equals the local copy; org is a scratch org (prod and the Dev Hub refused, verified against the real org list); every target field exists and is visible (verified against the real `dev-scratch`). Parents first, a failed parent stops the children, every step is audited, a reconciliation report is written
- [x] Reconciliation verifies against the org itself, not just the job results: counts per object tagged `AcquiredCo`, children re-parented to Core, no `AcquiredCo` case without a Priority (proves the trigger fired)
- [x] 72 offline tests at Day 4 (93 now, with the new-field, GitHub-App and opener tests), including a stateful fake Salesforce: apply, second run creates 0 and updates all, gates refuse before any write, failed parents stop the run, a trigger that did not fire is caught
- [x] Dry run against the real plan (`6a34d427a9a4`, merged): 462 accounts load, 23 merge into Core, 956 contacts, 753 cases, 106 rows rejected with reasons. Wrote nothing
- [x] Real `--apply` against `dev-scratch` (Nov 27). The job-id parsing and the `Account.External_Id__c` relationship header both worked on real Bulk output. Found that the org's own **Contact duplicate rule** rejects 8 contacts (`DUPLICATES_DETECTED`; the synthetic names come from only 400 combinations). Reported as rejected by the org, never bypassed
- [x] Real run 2 created the 753 cases; real run 3 **created 0 records** and updated 462 accounts, 948 contacts and 753 cases (idempotent on the real org). All 6 checks verified in the org on both: counts tagged `AcquiredCo`, 56 contacts and 44 cases re-parented to Core, no case without a Priority. Spot-checks: the 7 unrecognized priorities landed as Medium, case statuses are only New/Working/Escalated, all 50 Core accounts untouched
- [x] Design fix from that run: only a rejected *account* stops the run (contacts and cases have no children); rows the org rejects are reported and the expected counts exclude them
- Not built: rollback (the `Source_System__c = 'AcquiredCo'` tag keeps it possible), loads to anything but scratch orgs, volume tuning

## Agent GitHub identity (GitHub App)
Why: logged in as the owner, `gh` lets the agent do anything the owner can. With the App, its PRs are authored by `<app>[bot]`, its token lasts an hour and covers one repo, and the owner's keychain, ssh key and `gh` login are never used.

One-time setup (you do this; about 5 minutes):
1. GitHub > Settings > Developer settings > GitHub Apps > New GitHub App. Name `acq-onboarding-planner`, any homepage URL, **uncheck Webhook active**. Repository permissions: **Contents: Read and write**, **Pull requests: Read and write** (Metadata: read is added automatically). Nothing else. "Only on this account".
2. On the App page, **Generate a private key** (a `.pem` downloads). `mkdir -p ~/.config/acq-onboarding && mv ~/Downloads/<file>.pem ~/.config/acq-onboarding/planner.pem && chmod 600 ~/.config/acq-onboarding/planner.pem`. The code refuses a key other users can read.
3. Install App > install on **Only select repositories** > `acq-onboarding`. The number at the end of the installation URL (`.../settings/installations/<number>`) is the installation id. The App id is on the App's page.
4. Put `GH_APP_ID`, `GH_APP_INSTALLATION_ID`, `GH_APP_PRIVATE_KEY_FILE` in `.env` (gitignored; see `.env.example`).
5. `agent/.venv/bin/python agent/plan.py --org dev-scratch --open-pr` prints `GitHub identity: github-app/<slug>, token expires ...` and records it in the audit log.

**What the token cannot stop:** GitHub lets any token that can push a branch also merge a PR, so the limit has to come from the ruleset. On Nov 28 the `Main Protection` ruleset was changed to require **1 approving review**, with the repository admin role as a bypass actor for pull requests only so the owner's own PRs still merge. The App is not in the bypass list. Verified by the owner on the App's PR #12 (Nov 28): the merge needs 1 approval, and the admin bypass lets the owner merge.

## Live eval in CI
The `validate` job runs the real agent only when a PR changes `agent/plan.py`, `tools.py`, `mcp_bridge.py`, `eval_plan.py`, `agent/evals/`, `agent/data/generate.py`, `agent/requirements.txt` or `force-app/`. It seeds the CI scratch org with the 50 Core accounts, runs `plan.py` (read-only, no PR), then `eval_plan.py` against ground truth regenerated from the fixed seed. Cost about $0.22 per run.
- Credentials: **no stored key.** The job uses Anthropic Workload Identity Federation: it trades GitHub's one-job identity token for a 10-minute Anthropic token (the SDK does the exchange when it finds `ANTHROPIC_IDENTITY_TOKEN_FILE`). One-time setup in the Claude Console > Settings > Workload identity > Connect workload > **GitHub Actions**. Workspace `sf-ci-eval` (own spend limit). Service account `ci-live-eval`, a member of `sf-ci-eval` only, lowest role that can call the Messages API. Federation rule: subject pattern `repo:pranavrd@34604452/acq-onboarding@1472492426:pull_request` (exact, no `*`; this repo uses GitHub's immutable subject claim, so the plain `repo:owner/name:pull_request` form is rejected with a bare 401. Check yours: `gh api repos/<owner>/<repo>/actions/oidc/customization/sub`), CEL `claims.event_name == "pull_request"`, claims `repository_owner=pranavrd`, `repository=pranavrd/acq-onboarding`, `repository_owner_id=34604452`, audience `https://api.anthropic.com`, enabled in `sf-ci-eval` only, scope `workspace:developer`, lifetime 600. Then set four repo *variables* (IDs, not secrets): `ANTHROPIC_ORGANIZATION_ID`, `ANTHROPIC_SERVICE_ACCOUNT_ID`, `ANTHROPIC_FEDERATION_RULE_ID`, `ANTHROPIC_WORKSPACE_ID` (`gh variable set <name>`). A denied exchange only says "Authentication failed"; the console's authentication history page shows the reason. Only PR runs match, so a manual `workflow_dispatch` run would be denied until a second rule is added. Docs: platform.claude.com/docs/en/manage-claude/wif-providers/github-actions. If the variables are missing the job fails with that message.
- Exposure: a PR run's identity is `repo:<owner>/<repo>:pull_request`, so the rule cannot be pinned to `main`, and a PR from this repo can edit the workflow and obtain a token. What the rule limits is what that token can do (one workspace, spend limit, 10 minutes). Fine for a one-owner repo; with other contributors, run the eval from a GitHub environment with required reviewers and match `...:environment:<name>`. Fork PRs get no identity token at all.
- Non-deterministic: the model can fail an eval it passed yesterday (the first live run did). A red run means look at the uploaded plan and audit log, not rerun until green. After one clean run, add the check to the ruleset's required checks if you want it blocking beyond `validate`.

## Known tradeoffs
- `@salesforce/mcp` reached end of life on 2026-11-02. It is pinned and still installs. Production would use Salesforce's hosted MCP servers with per-user OAuth.
- The DX MCP server has no read-only mode, so read-only comes from server flags plus the allowlist in `mcp_bridge.py` and `plan.py`.

## Gotchas hit (good interview material)
- `sf` CLI crashed on Node 20.20; fixed by using Node 22 in CI.
- Dev Hub authenticated through an External Client App can't be replicated by scratch org signup; CI sets `SF_SCRATCH_SIGNUP_CONNECTED_APP=PlatformCLI` and a callback URL for creation only.
- Classic branch protection API returns 404 for rulesets; use `/rules/branches/main`.
- Metadata-deployed custom fields have no field-level security for anyone until a permission set grants it. Describe, SOQL and Bulk upsert hide them (error: "does not match an External ID"), while Apex tests still pass because Apex runs in system mode. After creating a scratch org run `sf org assign permset --name Acquisition_Onboarding --target-org dev-scratch`.
- Bulk API wants LF line endings; Python's `csv` writes CRLF unless `lineterminator="\n"`.
- The org's own duplicate rules apply to Bulk loads: `DUPLICATES_DETECTED` rejects individual rows. Report them; do not bypass an org's governance. A rejected parent must stop its children, a rejected leaf must not stop anything.

Only claim what is checked off.
