# Demo walkthrough

The main flows, using the committed plan `plans/6a34d427a9a4`. Set up a scratch org first ([README](README.md#getting-started)). All data is synthetic.

## 1. The pipeline blocks a risky change

[PR #2](https://github.com/pranavrd/acq-onboarding/pull/2) adds Modify All Data to a permission set. The compliance gate in `validate` fails it and names the file and line.

## 2. The agent proposes, a person approves

[PR #8](https://github.com/pranavrd/acq-onboarding/pull/8) is a plan opened by the agent, with the eval report and the items that need a human decision in its description. Merging it is the approval.

Every tool call made during a planning run is in the local audit log:

```bash
sqlite3 -header -column agent/audit.sqlite "select id, step, tool, decision from audit where run_id='<run_id>'"
```

## 3. The load refuses what is not approved

Production is refused (replace `<prod-alias>`):

```bash
python3 agent/execute.py --plan plans/6a34d427a9a4 --org <prod-alias>
```

A plan that is not on `main` is refused too.

## 4. Dry run

```bash
python3 agent/execute.py --plan plans/6a34d427a9a4 --org dev-scratch
```

Expected: of 500 accounts, 462 load, 23 merge into existing accounts and 15 are rejected; 956 contacts and 753 cases are ready to load. Each rejected row is listed with a reason.

## 5. Apply, then apply again

```bash
python3 agent/execute.py --plan plans/6a34d427a9a4 --org dev-scratch --apply
```

On a fresh org: 462 accounts, 948 contacts and 753 cases are created. The org's Contact duplicate rule rejects the other 8 contacts, which the report lists separately.

Running the same command again creates nothing and updates the existing records. Contacts and cases belonging to merged accounts are attached to the existing Core accounts.
