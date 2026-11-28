# Onboarding plan `604c7509c5a9`

Model: `claude-sonnet-5-5` | tool calls: 15 | tokens in/out: 44419/8125

Read-only plan. Nothing was written to any org.

## Needs a human (8)

- **mapping** `accounts.legacy_health_score`: no target field (confidence 0.8)
- **mapping** `cases.status`: low confidence (confidence 0.6)
- **mapping** `cases.created_date`: low confidence (confidence 0.6)
- **data_quality** `accounts.csv (5 rows: ACQ-A-00186, ACQ-A-00030, ACQ-A-00102, ACQ-A-00195, ACQ-A-00012)`: duplicate acq_account_id (count = distinct ids that appear more than once)
- **data_quality** `accounts.csv (56 rows: ACQ-A-00492, ACQ-A-00100, ACQ-A-00310, ACQ-A-00241, ACQ-A-00166, ACQ-A-00309, ACQ-A-00175, ACQ-A-00066, ACQ-A-00213, ACQ-A-00101)`: blank tier
- **data_quality** `contacts.csv (15 rows: ACQ-C-00008, ACQ-C-00041, ACQ-C-00094, ACQ-C-00253, ACQ-C-00283, ACQ-C-00337, ACQ-C-00457, ACQ-C-00474, ACQ-C-00503, ACQ-C-00515)`: blank email
- **data_quality** `cases.csv (8 rows: ACQ-K-00067, ACQ-K-00317, ACQ-K-00384, ACQ-K-00389, ACQ-K-00494, ACQ-K-00514, ACQ-K-00660, ACQ-K-00664)`: blank subject
- **data_quality** `cases.csv (8 rows: ACQ-K-00015, ACQ-K-00160, ACQ-K-00174, ACQ-K-00175, ACQ-K-00180, ACQ-K-00322, ACQ-K-00351, ACQ-K-00388)`: unrecognized priority (the Apex normalizer defaults these to Medium)

## Field mappings

| Source | Target | Transform | Confidence | Reasoning |
|---|---|---|---|---|
| `accounts.acq_account_id` | `Account.External_Id__c` | none; set Source_System__c='AcquiredCo' | 0.95 | Unique external ID field exists; dedupe on it |
| `accounts.company_name` | `Account.Name` | trim, collapse double spaces; blank rows rejected | 0.95 | Direct name mapping |
| `accounts.industry` | `Account.Industry` | none | 0.93 | All 8 source values (Media, Finance, Healthcare, Manufacturing, Energy, Retail, Transportation, Technology) verified present in the Industry picklist |
| `accounts.tier` | `Account.Customer_Tier__c` | none (raw value, blank stays blank) | 0.95 | Org field holds raw acquired tier, Text 40 |
| `accounts.website` | `Account.Website` | none | 0.95 | Direct |
| `accounts.billing_city` | `Account.BillingCity` | none | 0.93 | Component of BillingAddress |
| `accounts.billing_country` | `Account.BillingCountry` | none (ISO 2-letter codes) | 0.85 | Standard address field; country code format may depend on state/country picklist settings |
| `accounts.annual_revenue` | `Account.AnnualRevenue` | numeric parse; non-positive/non-numeric rows set to null and flagged | 0.93 | Currency field |
| `accounts.employee_count` | `Account.NumberOfEmployees` | integer | 0.92 | Number(8,0) |
| `accounts.legacy_health_score` | `None` | none | 0.8 | No org field for health score; Description would lose structure. Proposed new field |
| `contacts.acq_contact_id` | `Contact.External_Id__c` | none; Source_System__c='AcquiredCo' | 0.93 | External ID field exists on Contact per instructions |
| `contacts.acq_account_id` | `Contact.AccountId` | lookup Account by External_Id__c (or matched Core account for duplicates); orphans rejected | 0.9 | Relationship via external id |
| `contacts.first_name` | `Contact.FirstName` | none | 0.97 | Direct |
| `contacts.last_name` | `Contact.LastName` | none | 0.97 | Direct |
| `contacts.email` | `Contact.Email` | none; blank stays null | 0.97 | Direct |
| `contacts.phone` | `Contact.Phone` | none | 0.95 | Direct |
| `contacts.title` | `Contact.Title` | none | 0.95 | Direct |
| `cases.acq_case_id` | `Case.External_Id__c` | none; Source_System__c='AcquiredCo' | 0.93 | External ID field exists on Case per instructions |
| `cases.acq_account_id` | `Case.AccountId` | lookup Account by External_Id__c (or matched Core account); orphans rejected | 0.9 | Relationship via external id |
| `cases.subject` | `Case.Subject` | none; blank subjects need a decision | 0.95 | Direct |
| `cases.priority` | `Case.Source_Priority__c` | load raw value; trigger normalizes to Priority High/Medium/Low, unknown -> Medium and flagged | 0.92 | Per org design, raw priority goes to Source_Priority__c |
| `cases.status` | `Case.Status` | open->New; in_progress->Working; escalated->Escalated; pending_customer->Working (needs human confirmation) | 0.6 | Picklist verified: New, Escalated, Closed, Working. No 'pending customer' value, so that mapping is a guess |
| `cases.created_date` | `Case.CreatedDate` | ISO date to datetime; requires Set Audit Fields permission at load | 0.6 | CreatedDate is only writable with audit-field permission; otherwise no target and the date is lost. Needs a decision |

## Duplicates of existing accounts (24)

- `ACQ-A-00019` -> `CORE-00031` (0.97): Same name after dropping 'The' and trailing period: Eagle Foods LLC
- `ACQ-A-00006` -> `CORE-00047` (0.97): Differs only by double space
- `ACQ-A-00013` -> `CORE-00036` (0.97): Differs only by double space
- `ACQ-A-00014` -> `CORE-00005` (0.97): Differs only by double space
- `ACQ-A-00017` -> `CORE-00027` (0.97): Same after dropping 'The' and period
- `ACQ-A-00015` -> `CORE-00046` (0.95): Uppercase and duplicated 'INC, INC.' suffix
- `ACQ-A-00007` -> `CORE-00017` (0.95): Case and ', INC.' suffix differences
- `ACQ-A-00002` -> `CORE-00048` (0.95): Case and ', INC.' suffix differences
- `ACQ-A-00011` -> `CORE-00016` (0.94): Corporation vs Corp, uppercase, extra Inc
- `ACQ-A-00024` -> `CORE-00023` (0.95): Case and ', INC.' suffix differences
- `ACQ-A-00010` -> `CORE-00011` (0.97): Differs only by double space
- `ACQ-A-00020` -> `CORE-00010` (0.94): Corporation vs Corp, uppercase, extra Inc
- `ACQ-A-00003` -> `CORE-00007` (0.95): Case and ', INC.' suffix differences
- `ACQ-A-00005` -> `CORE-00041` (0.9): Transposed letters typo (aMterials)
- `ACQ-A-00022` -> `CORE-00008` (0.9): Transposed letters typo (nAalytics)
- `ACQ-A-00009` -> `CORE-00006` (0.9): Typo/space shift (Pionee rSystems)
- `ACQ-A-00016` -> `CORE-00001` (0.9): Transposed letters (Quratz)
- `ACQ-A-00023` -> `CORE-00032` (0.9): Transposed letters (Xneon)
- `ACQ-A-00004` -> `CORE-00014` (0.9): Transposed letters (Faclon)
- `ACQ-A-00025` -> `CORE-00028` (0.9): Transposed letters (Garnite)
- `ACQ-A-00001` -> `CORE-00040` (0.88): Transposed letters (Yodner)
- `ACQ-A-00012` -> `CORE-00012` (0.88): Transposed letters (Reatil). Also listed as a duplicate acq id, so review
- `ACQ-A-00008` -> `CORE-00043` (0.88): Transposed letters (Keystnoe)
- `ACQ-A-00018` -> `CORE-00029` (0.88): Transposed letters (Enregy)

## Proposed new fields

- `Account.Legacy_Health_Score__c` (Number(3,0)): Acquired company's 0-100 health score has no org equivalent and could support churn and CS analysis

## Data quality issues (9)

- `accounts.csv`: blank company_name (5 rows; e.g. ACQ-A-00297, ACQ-A-00264, ACQ-A-00287, ACQ-A-00172, ACQ-A-00452) -> reject
- `accounts.csv`: duplicate acq_account_id (count = distinct ids that appear more than once) (5 rows; e.g. ACQ-A-00186, ACQ-A-00030, ACQ-A-00102, ACQ-A-00195, ACQ-A-00012) -> needs_human
- `accounts.csv`: annual_revenue is not a positive number (5 rows; e.g. ACQ-A-00100, ACQ-A-00096, ACQ-A-00056, ACQ-A-00161, ACQ-A-00091) -> fix
- `accounts.csv`: blank tier (56 rows; e.g. ACQ-A-00492, ACQ-A-00100, ACQ-A-00310, ACQ-A-00241, ACQ-A-00166, ACQ-A-00309, ACQ-A-00175, ACQ-A-00066, ACQ-A-00213, ACQ-A-00101) -> needs_human
- `contacts.csv`: blank email (15 rows; e.g. ACQ-C-00008, ACQ-C-00041, ACQ-C-00094, ACQ-C-00253, ACQ-C-00283, ACQ-C-00337, ACQ-C-00457, ACQ-C-00474, ACQ-C-00503, ACQ-C-00515) -> needs_human
- `contacts.csv`: orphaned acq_account_id (no such account in accounts.csv) (15 rows; e.g. ACQ-C-00066, ACQ-C-00147, ACQ-C-00207, ACQ-C-00295, ACQ-C-00409, ACQ-C-00470, ACQ-C-00472, ACQ-C-00539, ACQ-C-00590, ACQ-C-00734) -> reject
- `cases.csv`: blank subject (8 rows; e.g. ACQ-K-00067, ACQ-K-00317, ACQ-K-00384, ACQ-K-00389, ACQ-K-00494, ACQ-K-00514, ACQ-K-00660, ACQ-K-00664) -> needs_human
- `cases.csv`: orphaned acq_account_id (no such account in accounts.csv) (8 rows; e.g. ACQ-K-00231, ACQ-K-00353, ACQ-K-00496, ACQ-K-00497, ACQ-K-00536, ACQ-K-00538, ACQ-K-00602, ACQ-K-00685) -> reject
- `cases.csv`: unrecognized priority (the Apex normalizer defaults these to Medium) (8 rows; e.g. ACQ-K-00015, ACQ-K-00160, ACQ-K-00174, ACQ-K-00175, ACQ-K-00180, ACQ-K-00322, ACQ-K-00351, ACQ-K-00388) -> needs_human

## Notes

Org checks: Industry picklist contains all 8 source values. Source_System__c allows AcquiredCo and Core, so use AcquiredCo for loaded rows. Case Status allows New, Escalated, Closed and Working only. pending_customer has no equivalent. I mapped it to Working at low confidence. Either add a picklist value or have a human confirm. Dedupe: fuzzy_match at threshold 0.8 returned 24 candidates against the 50 Core accounts. All are the same company with a typo, case, 'The' prefix, spacing or suffix difference, and I judged them real duplicates. For these, do not create new Accounts. Link the acquired contacts and cases to the Core account and consider storing the ACQ id. The match was not run below 0.8, so some duplicates with larger name differences may be missed. Unrecognized priorities (banana, tbd, ???, ASAP!!) will default to Medium and need review. Case created_date needs Set Audit Fields or it is lost. Account ACQ-A-00012 is both a duplicate acq id and a fuzzy match, so review it first. Orphaned contacts and cases are rejected, though some may be reachable if the missing accounts are in the duplicate or rejected rows. Check this with the source team.
