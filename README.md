# acq-onboarding

A gated Salesforce release pipeline, plus a read-only AI agent that plans the migration of an acquired company's accounts, contacts and cases into a Customer Success org.

The agent proposes a plan. A person approves it by merging a pull request. A deterministic executor loads it, and refuses anything that has not been approved. All data in this repository is synthetic.

- [Architecture](ARCHITECTURE.md): diagrams of the whole system, planning, CI and release, and the load
- [Load decisions](DECISIONS.md): how ambiguous source data is handled
- [Demo walkthrough](DEMO.md): the main flows, with commands

## Components

| Path | Purpose |
| --- | --- |
| `force-app/` | Salesforce metadata: source-tracking and external ID fields, `Customer_Tier__c`, the `Acquisition_Onboarding` permission set, and a Case trigger that normalizes priority |
| `.github/workflows/pr.yml` | Pull request validation: scratch org, deploy, Apex tests, coverage gate, compliance gate, Code Analyzer, live agent eval |
| `.github/workflows/deploy.yml` | Release on merge to `main`: JWT login, check-only validation, quick deploy |
| `scripts/` | Compliance gate (blocks risky permissions) and coverage gate |
| `agent/plan.py` | Planning agent: tool loop over the Claude Messages API |
| `agent/eval_plan.py` | Scores a plan against a golden mapping and seeded ground truth |
| `agent/open_pr.py`, `new_fields.py`, `gh_auth.py` | Opens the plan as a pull request, generates metadata for proposed fields, authenticates as a GitHub App |
| `agent/execute.py`, `load_rules.py` | Loads an approved plan into a scratch org and reconciles the result |
| `agent/data/generate.py` | Deterministic synthetic exports: 500 accounts, 1,000 contacts, 800 cases, with seeded duplicates and bad rows |

## Safety model

**Planning is read-only.**
- The agent has local CSV tools and a single org tool, `run_soql_query`, restricted to `SELECT`. The org, directory and API arguments are set in code and hidden from the model.
- The ground truth used for scoring is out of the agent's reach.
- Every tool call is allowlisted and recorded in an append-only SQLite audit log; database triggers block updates and deletes.

**Plans are evaluated before they are proposed.** The eval requires mapping accuracy of at least 90%, no confident wrong mappings, duplicate precision of at least 95% and recall of at least 90%, and exact counts for every data-quality issue. A failing plan is not opened as a pull request unless `--open-pr-anyway` is passed.

**Pull requests are narrow.** A plan PR adds the plan files and any generated field metadata on a new `plan/<run_id>` branch, built in a temporary worktree. It never force-pushes, overwrites a remote branch or merges.

**New fields come from templates.** The model never writes XML. Proposed fields are limited to Account, Contact and Case, a fixed list of types and at most five per plan, with a permission set that grants field access only. Merging such a PR deploys the fields to production. The executor does not yet load into them and refuses a plan that maps a column to one.

**Loading is gated.**
- Dry run by default; `--apply` is required to write.
- The plan must be on `origin/main` and match the local copy.
- The target must be a scratch org. Production and the Dev Hub are refused.
- Every target field must exist and be visible.
- No row may upsert onto a record that this migration did not create, and every merge target must be an existing Core account.
- Accounts load first, then contacts and cases, as upserts on `External_Id__c`, so reruns do not create duplicates.
- Results are verified by querying the org, and written to a reconciliation report.

## Results

Measured on the synthetic data set.

| | |
| --- | --- |
| Column mappings | 23/23 correct |
| Duplicate detection | 100% precision, 96% recall |
| Data-quality counts | 8/8 exact |
| Cost per planning run | about $0.22 |
| Records loaded into a scratch org | 462 accounts (23 more merged into existing ones), 948 contacts, 753 cases |
| Rerunning the load | 0 records created |

The org's own Contact duplicate rule rejected 8 contacts. They are reported as rejected and the rule is not bypassed.

## Getting started

Requires the Salesforce CLI (Node 22), Python 3 and a Dev Hub.

```bash
python3 -m venv agent/.venv && agent/.venv/bin/pip install -r agent/requirements.txt
```
```bash
python3 agent/data/generate.py
```
```bash
sf org create scratch --definition-file config/project-scratch-def.json --alias dev-scratch --duration-days 7
```
```bash
sf project deploy start --target-org dev-scratch && sf org assign permset --name Acquisition_Onboarding --target-org dev-scratch
```
```bash
sf data upsert bulk --sobject Account --file agent/data/truth/existing_accounts.csv --external-id External_Id__c --target-org dev-scratch --wait 10
```

Authenticate to Anthropic with `ant auth login`, or set `ANTHROPIC_API_KEY` in `.env`. Then plan:

```bash
agent/.venv/bin/python agent/plan.py --org dev-scratch
```

Load an approved plan (add `--apply` to write):

```bash
python3 agent/execute.py --plan plans/<run_id> --org dev-scratch
```

Run the offline tests (no API key or network needed):

```bash
agent/.venv/bin/python -m unittest discover -s agent/tests
```

## GitHub App identity

`--open-pr` authenticates as a GitHub App rather than with a personal login. The token lasts one hour, covers only this repository with `contents:write` and `pull_requests:write`, and is rejected by the code if GitHub grants more. Pass `--as-me` to use your own `gh` login instead.

1. Create a GitHub App with the webhook disabled and repository permissions **Contents: Read and write** and **Pull requests: Read and write**.
2. Generate a private key, store it outside the repository and restrict it: `chmod 600 <key>.pem`.
3. Install the App on this repository only.
4. Set `GH_APP_ID`, `GH_APP_INSTALLATION_ID` and `GH_APP_PRIVATE_KEY_FILE` in `.env` (see `.env.example`).

A token that can push a branch can also merge a pull request, so merging is restricted by the branch ruleset: `main` requires the `validate` check and one approving review. Repository admins can bypass the review for pull requests; the App cannot.

## Live eval in CI

When a pull request changes the agent, the eval, the data generator, `requirements.txt` or `force-app/`, the `validate` job runs the real agent against the CI scratch org and scores the plan. The report is added to the job summary, and the plan and audit log are uploaded.

No API key is stored. The job exchanges GitHub's OIDC token for a short-lived Anthropic token using [workload identity federation](https://platform.claude.com/docs/en/manage-claude/wif-providers/github-actions):

1. In the Claude Console, create a dedicated workspace with a spend limit and a service account that can only call the Messages API.
2. Add a GitHub Actions federation rule with audience `https://api.anthropic.com`, an exact subject for this repository's pull requests, and the condition `claims.event_name == "pull_request"`.
3. Set the repository variables `ANTHROPIC_ORGANIZATION_ID`, `ANTHROPIC_SERVICE_ACCOUNT_ID`, `ANTHROPIC_FEDERATION_RULE_ID` and `ANTHROPIC_WORKSPACE_ID`. The job fails if they are missing.

Notes:
- Repositories using GitHub's immutable subject claim need the `repo:<owner>@<owner-id>/<repo>@<repo-id>:pull_request` form. Check with `gh api repos/<owner>/<repo>/actions/oidc/customization/sub`.
- A pull request from a branch in this repository can edit the workflow and obtain a token. The workspace limits and 10-minute lifetime bound what it can do. With more contributors, run the eval from a GitHub environment with required reviewers. Fork pull requests receive no identity token.
- The model is not deterministic. Investigate a failed eval using the uploaded plan and audit log.
- Only pull request runs match the rule; a manual workflow run is denied.

## Limitations

- Loads target scratch orgs only. There is no rollback, although every loaded record is tagged `Source_System__c = 'AcquiredCo'`.
- Load volume has not been tuned.
- `Case.CreatedDate` is not loaded, and customer tier is stored as the raw source text.
- `@salesforce/mcp` reached end of life on 2026-11-02 and is pinned to 0.30.15. A production system should use Salesforce's hosted MCP servers with per-user OAuth.
- The DX MCP server has no read-only mode; read-only access is enforced by server flags and the allowlist in `mcp_bridge.py` and `plan.py`.

## Troubleshooting

- The `sf` CLI crashed on Node 20.20. CI uses Node 22.
- If the Dev Hub is authenticated through an External Client App, scratch org creation needs `SF_SCRATCH_SIGNUP_CONNECTED_APP=PlatformCLI` and `SF_SCRATCH_SIGNUP_CALLBACK_URL=http://localhost:1717/OauthRedirect`.
- Custom fields deployed as metadata are hidden until a permission set grants field-level security. Bulk upsert then fails with "does not match an External ID", while Apex tests still pass because they run in system mode.
- Bulk API expects LF line endings; set `lineterminator="\n"` with Python's `csv` module.
- Repository rulesets are not visible through the classic branch protection API; use `/rules/branches/main`.
