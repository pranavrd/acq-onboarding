# Demo run script (about 8 minutes, 6 if you skip act 5)

One sentence to open with: *"I built a gated release pipeline for a Salesforce org, then put a read-only agent on top that plans an acquisition data migration. It can only read and propose. A human approves by merging, and the load refuses anything that isn't approved."*

Everything below is on the synthetic AcquiredCo data. Say so once, early.

## Before you start

**Saturday**
1. Merge PR #10 (already green), then `git checkout main && git pull`. The demo needs its fix.
2. Do one full rehearsal against `dev-scratch`. It expires **Nov 28**, so it will be gone by Sunday.

**Sunday, 30 minutes before.** Recreate the org so the first apply shows real "created" numbers (about 2 minutes, run from `acq-onboarding/`):
```bash
sf org delete scratch --target-org dev-scratch --no-prompt
```
```bash
SF_SCRATCH_SIGNUP_CONNECTED_APP=PlatformCLI SF_SCRATCH_SIGNUP_CALLBACK_URL=http://localhost:1717/OauthRedirect sf org create scratch --definition-file config/project-scratch-def.json --alias dev-scratch --duration-days 7 --target-dev-hub devhub-jwt
```
```bash
sf project deploy start --target-org dev-scratch && sf org assign permset --name Acquisition_Onboarding --target-org dev-scratch
```
```bash
sf data upsert bulk --sobject Account --file agent/data/truth/existing_accounts.csv --external-id External_Id__c --target-org dev-scratch --wait 10
```
If the create fails on the Dev Hub's connected app, the env vars above are the fix that worked in CI; if it still fails, `sf org login web --alias devhub-web --set-default-dev-hub` and use `devhub-web`. The Dev Hub has a low scratch-org limit, so delete before you create.

**Preflight (all four must be true)**
```bash
sf org list | grep dev-scratch        # Active
sf data query -q "SELECT COUNT(Id) n FROM Account WHERE Source_System__c = 'Core'" --target-org dev-scratch   # 50
sf data query -q "SELECT COUNT(Id) n FROM Account WHERE Source_System__c = 'AcquiredCo'" --target-org dev-scratch   # 0
git branch --show-current && git status --short   # main, no executor changes
```
The Core count matters: without the 50 Core accounts, every re-parented contact and case fails and the dry run will not warn you.

**Browser tabs, in order**
1. https://github.com/pranavrd/acq-onboarding/pull/2 (the red PR: Checks tab, compliance gate step)
2. https://github.com/pranavrd/acq-onboarding/pull/8 (the agent's plan PR)
3. `reconciliation/47c310d76bce/reconciliation.md` (the failed first load; local file, keep it)

## Act 1 (1 min): the pipeline says no
Tab 1. Open the failed `validate` run, the **Compliance gate** step.
> "This PR adds Modify All Data to a permission set. The Apex tests would pass. The gate blocks it and names the file and line. Every merge also runs a scratch org, coverage, Code Analyzer, and the prod deploy is validate-then-quick-deploy over JWT, no passwords."

## Act 2 (1.5 min): the agent proposes, a human approves
Tab 2. Scroll the PR body: the eval report and the "Needs a human" list.
> "The agent read the exports and the org, and opened this PR. 23 of 23 columns mapped correctly against a golden file, 24 of 24 duplicate claims right, and every seeded data-quality problem counted exactly. It flagged what it wasn't sure of, like the status mapping at 0.6, for a human. Merging this PR is the approval."

Then the audit trail:
```bash
sqlite3 -header -column agent/audit.sqlite "select id, step, tool, decision from audit where run_id='6a34d427a9a4'"
```
> "Every call it made, logged in an append-only table. The database itself blocks updates and deletes. It only ever had one org tool, run_soql_query, and the org and directory are set in code, not by the model."

## Act 3 (3 min): the load refuses, then loads
**Refusals first** (each takes under 5 seconds and writes nothing):
```bash
python3 -I agent/execute.py --plan plans/6a34d427a9a4 --org prod-jwt
```
> "Prod is refused. The load only runs against scratch orgs."
```bash
python3 -I agent/execute.py --plan plans/0e9c22191ff9 --org dev-scratch
```
> "An unmerged plan is refused. No approval, no load."

**Dry run** (about 7 seconds):
```bash
python3 -I agent/execute.py --plan plans/6a34d427a9a4 --org dev-scratch
```
Read the table: **500 accounts in, 462 load, 23 merge into existing Core accounts, 15 rejected. 956 contacts, 753 cases.** Point at the rejected-rows section.
> "Nothing partial lands silently. Every row is loaded, merged, or rejected with a reason. Bad rows, shared ids, orphans."

**Apply** (about 65 seconds; talk through it):
```bash
python3 -I agent/execute.py --plan plans/6a34d427a9a4 --org dev-scratch --apply
```
Expect on a fresh org: accounts 462 created, contacts 948 created and **8 rejected by the org**, cases 753 created, and a "Verified in the org" table, all ok. (See act 5 for the 8.)

**Apply again** (about 65 seconds):
```bash
python3 -I agent/execute.py --plan plans/6a34d427a9a4 --org dev-scratch --apply
```
**0 created, everything updated.**
> "Upsert on an external id, so a rerun is safe. And the checks come from querying the org, not from the job results."

## Act 4 (30 sec): where it merges
> "23 duplicates were merged into existing Core accounts, so no duplicate account was created. Their contacts and cases moved to the Core account: 56 contacts and 44 cases, and I verified those counts in the org. The plan said 57 contacts; one of them was among the 8 the org rejected, and the check expects that."

## Act 5 (1 min, optional): the thing that went wrong
Tab 3. Show the STOPPED line and the 8 `DUPLICATES_DETECTED`.
> "The first real load hit the org's own Contact duplicate rule, which rejected 8 contacts. I didn't bypass it, because that's the org's governance. It also exposed a flaw in my design: I'd stopped the whole run, but nothing depends on contacts. Now only a failed account stops the run, and org rejections get their own report section."

## Say these before they ask
- Synthetic data, a scratch org, never prod.
- The live eval runs in CI on PRs that touch agent code: real model, a fresh scratch org, keyless auth (GitHub OIDC to Anthropic workload identity federation, no stored API key). It is non-deterministic: a red run means read the uploaded plan and audit log.
- The agent opens PRs as a GitHub App: a one-hour token limited to this repo with contents and pull-request write. GitHub lets that token merge too, so the ruleset requires 1 approving review and only I bypass it. I opened one real PR as the App and confirmed its merge needs an approval; my admin bypass is what lets me merge.
- The Salesforce DX MCP server reached end of life on Nov 2. I pinned it. In production I'd use Salesforce's hosted MCP servers with per-user OAuth.
- No rollback. Everything the load creates is tagged `Source_System__c = AcquiredCo`, so one could be built.
- `Case.CreatedDate` isn't loaded (it needs Set Audit Fields). Tier loads as raw text, not a normalized picklist.
- The agent missed 1 of the 25 seeded duplicates. I tuned the matcher to avoid false positives, not to hit 100%.

## If something breaks
- **Org gone or expired:** skip the live runs. Show `reconciliation/70479b93c8f6` and `ea76463da374` (the real second and third runs) and the dry-run report `8f5ad41bb969`.
- **A gate refuses unexpectedly:** read the message aloud. Every one says what to fix, and that is the feature.
- **Apply stops with a mismatch:** that's the check doing its job. Say so, show the report, and move to act 5.
- **No network:** the refusals, dry run and audit query all work offline except the org reads; the PR tabs don't. Have screenshots of tabs 1 and 2.
- **You're short on time:** acts 1, 3 (refusals and dry run only), and 5. That's 4 minutes.

## Don't claim
- That it ran at scale, or against production.
- That the agent loads data. It only plans. The executor is plain code behind gates.
- Anything not checked off in the README.
