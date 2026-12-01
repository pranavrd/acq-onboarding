# Architecture

Four diagrams of how the project fits together. GitHub renders them. Drawn from the Eraser.io export and corrected against the code on Dec 1.

The one rule behind all of it: the agent proposes, a human approves by merging, and plain code loads. Nothing the model produces is trusted to write.

## 1. End to end

```mermaid
flowchart LR
  subgraph SRC["Source data (synthetic)"]
    EX["AcquiredCo exports<br/>accounts.csv, contacts.csv, cases.csv"]
    CORE["existing_accounts.csv<br/>50 Core accounts"]
    TRUTH["truth.json<br/>answer key, hidden from the agent"]
  end

  subgraph PLANNING["Read-only planning (agent/plan.py)"]
    AGENT["Planning agent<br/>read-only SOQL, no Salesforce writes<br/>every call allowlisted and audited"]
    PLAN["Plan: plan.json + plan.md<br/>plus new-field metadata files"]
    EVAL["Eval gate (eval_plan.py)<br/>fails the plan before any PR"]
  end

  subgraph DELIVERY["GitHub"]
    PR["Plan PR<br/>opened by the GitHub App"]
    CI["validate (CI)<br/>see diagram 2"]
    REVIEW["Human approval<br/>1 review, owner bypass"]
    MAIN["Plan merged to main<br/>merge = approval"]
    DEPLOY["deploy.yml<br/>runs on every push to main"]
  end

  subgraph ORGS["Salesforce orgs"]
    SCRATCH["Scratch org<br/>dev-scratch or CI scratch"]
    PROD["Production org"]
  end

  EXEC["Load executor (execute.py)<br/>run by a human, dry run by default<br/>see diagram 4"]

  EX --> AGENT
  CORE -. "seeded into" .-> SCRATCH
  AGENT -- "read-only SOQL" --> SCRATCH
  AGENT --> PLAN
  PLAN --> EVAL
  TRUTH -.-> EVAL
  EVAL -- "pass" --> PR
  PR --> CI
  PR --> REVIEW
  CI --> MAIN
  REVIEW --> MAIN
  MAIN -- "human runs it" --> EXEC
  EXEC -- "upserts, scratch only" --> SCRATCH
  MAIN --> DEPLOY
  DEPLOY -- "validate, then quick deploy" --> PROD
```

Notes:
- The executor never targets production, and its first gate checks the plan is on `origin/main`.
- `deploy.yml` deploys `force-app/` metadata. A plan-only PR changes no metadata, so it deploys nothing. A plan PR that carries new fields does deploy them to production on merge.
- The load is not triggered by the merge. A person runs `execute.py` afterwards.

## 2. The plan

```mermaid
flowchart TB
  EX["Exports + existing accounts"] --> TOOLS["Local tools<br/>read_csv_sample, column_values,<br/>profile_quality, fuzzy_match"]
  ORG["Scratch org via the DX MCP server<br/>one tool: run_soql_query, SELECT only"] --> LOOP
  TOOLS --> LOOP["Messages API tool loop<br/>claude-sonnet-5-5"]
  LOOP --> AUDIT[("Audit log<br/>append-only SQLite")]
  LOOP --> FINAL["validate_plan + finalize_plan<br/>needs-a-human list computed in code"]
  FINAL --> PLANFILES["plans/run_id/plan.json + plan.md"]
  PLANFILES --> EVAL["eval_plan.py<br/>mapping accuracy, confident-wrong,<br/>dedupe precision and recall,<br/>data-quality counts"]
  EVAL -- "pass" --> OPEN["open_pr.py<br/>throwaway worktree, GitHub App token"]
  EVAL -- "fail" --> STOP["No PR opened"]
  OPEN --> PR["Plan PR: 2 plan files<br/>+ generated new-field files<br/>eval report in the body"]
```

The PR proposes changes. It does not load records.

## 3. CI and release

```mermaid
flowchart TB
  subgraph PRLANE["Pull request: validate (pr.yml)"]
    direction TB
    A["JWT login to Dev Hub, create scratch org, deploy"] --> B["Apex tests"]
    B --> C["Coverage gate"]
    C --> D["Compliance gate<br/>blocks Modify All Data and similar"]
    D --> E["Code Analyzer"]
    E --> F{"Does the PR touch agent code<br/>or force-app?"}
    F -- "yes" --> G["Live eval: seed scratch org, run the real agent,<br/>score it against the answer key<br/>(keyless auth via OIDC)"]
    F -- "no" --> H["Delete scratch org"]
    G --> H
  end

  H --> GATE["Merge gate: validate green<br/>+ 1 approving review (owner bypass)"]
  GATE -- "failed check or no approval" --> BLOCK["Merge blocked"]
  GATE -- "pass" --> MAIN["main"]

  subgraph PRODLANE["Production release (deploy.yml)"]
    MAIN --> V["Check-only validate (JWT)"]
    V --> Q["Quick deploy"]
    Q --> PROD["Production org"]
  end
```

PR validation never deploys to production.

## 4. The load

```mermaid
flowchart TB
  APPROVED["Plan merged to main"] --> PRE
  subgraph GATES["Preflight gates (execute.py)"]
    PRE["Plan is on origin/main<br/>and equals the local copy"] --> SC["Org is a scratch org<br/>prod and Dev Hub refused"]
    SC --> FLD["Every target field exists and is visible"]
  end
  PRE -- "any gate fails" --> BLOCKED["Refuse: no writes"]
  SC -- "fails" --> BLOCKED
  FLD -- "fails" --> BLOCKED
  FLD --> RULES["load_rules.py<br/>every row: loaded, merged into Core, or rejected with a reason"]
  RULES --> DRY{"--apply?"}
  DRY -- "no (default)" --> DRYREPORT["Dry run report, nothing written"]
  DRY -- "yes" --> ACC["1. Accounts<br/>Bulk upsert on External_Id__c"]
  ACC -- "a rejected account stops the run" --> HALT["Stop and report"]
  ACC --> CON["2. Contacts<br/>linked to their account"]
  CON --> CAS["3. Cases<br/>linked to their account"]
  CAS --> REC["Reconcile against the org<br/>counts tagged AcquiredCo, re-parented children,<br/>no case without a Priority"]
  REC --> REP["Reconciliation report"]
  ACC --> SCR[("Scratch org")]
  CON --> SCR
  CAS --> SCR
  SCR --> REC
```

Rows the org itself rejects (for example its Contact duplicate rule) are reported, never bypassed. Production is outside this load path.
