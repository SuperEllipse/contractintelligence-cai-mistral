# Contract Intelligence: Cloudera + Mistral — Design (build version)

Status: build-ready, 30 Nov 2026. This file is the single source of truth for the code.
If code and this file disagree, this file wins; update it first, then the code.

## 1. What we are building

A demo for an Oil & Gas operator's **contracts department** (the buyer side of oilfield
service contracts). A contracts analyst uploads a vendor contract PDF and asks:

> "How much has Meridian Drilling overbilled us against the contract rates?"

A **Mistral Studio agent** answers by querying governed **Iceberg** tables in Cloudera
through an **MCP server** hosted as a Cloudera AI Application. The answer: a total, a
breakdown by overbilling pattern, the affected invoices, and the contract clause behind each.

Better-together message: Cloudera holds, governs and serves the data (Iceberg, Impala,
the apps). Mistral reads the document and reasons (OCR, extraction, agent, models).

## 2. Flow

| Step | What happens | Component |
| --- | --- | --- |
| 0 | Vendor and invoice tables already exist in Iceberg | `seed/` job |
| 1 | Analyst uploads a contract PDF in the web app | `app/` |
| 2 | PDF stored in the data lake (`CONTRACTS_RAW_PATH`, Ranger-governed); Mistral OCR reads it; Mistral Large extracts terms as JSON; analyst reviews and confirms; rows written to Iceberg | `app/` backend |
| 3 | Analyst asks a question; backend starts a conversation with the Mistral agent; the agent calls the MCP server's tools; the tools run SQL on Impala | `app/` → Mistral → `mcp_server/` → Impala |
| 4 | Answer returned with figures, clauses and the SQL used | `app/` |

Two credentials, two directions:
- `MISTRAL_API_KEY`: Cloudera → Mistral (OCR, extraction, conversations, agent setup).
- `MCP_API_KEY`: Mistral → our MCP server (sent by the Mistral connector as `Authorization: Bearer <key>`).
Never reuse one for the other.

## 3. Verified platform facts (tested 30 Nov 2026)

- Mistral API: `https://api.mistral.cloudera-applied-ai.com`. Models available include
  `mistral-large-4`, `mistral-medium-latest`, `mistral-small-latest`, `mistral-ocr-latest`.
- `POST /v1/ocr` works with a base64 data URL PDF. `POST /v1/conversations` and
  `/v1/agents` work. A wrong key returns 401.
- Mistral Studio Connectors work: a custom MCP connector pointing at a Cloudera AI
  Application URL (`https://<subdomain>.<workbench-domain>/mcp`) was registered, its
  tools listed, and an agent called a tool end to end.
- Connector tools appear to the agent as `<connector_name>_<tool_name>`, and tool calls
  appear in conversation outputs as entries of type `tool.execution`.
- Cloudera AI Applications must listen on `127.0.0.1:$CDSW_APP_PORT`.
- Cloudera AI runs Application and job scripts **inside a Jupyter kernel** that already
  has an asyncio loop. Entry scripts (`start_*.py`) must only launch the real server with
  `subprocess.run([sys.executable, ...], check=True)`.
- MCP Python SDK: pin `mcp<2` (v1 API, `from mcp.server.fastmcp import FastMCP`).
  Behind the Workbench proxy, disable DNS rebinding protection:
  `TransportSecuritySettings(enable_dns_rebinding_protection=False)`.
- For Mistral to reach an Application, the Application must have **unauthenticated
  access** enabled. Our own `MCP_API_KEY` check replaces Workbench sign-in.

Verified 30 Nov 2026 (`make check` all PASS): Mistral, Impala reader and writer through
impyla (HTTP transport, LDAP), and data lake writes with `hdfs dfs -put` to
`CONTRACTS_RAW_PATH` from a session with the Spark add-on.

Impala lessons: use the **workload user name** (e.g. `vishrajagopalan`, as shown by
`$HADOOP_USER_NAME`), not the short home-folder name or email, and the workload password
(single-quoted in `.env`). A 401 means wrong user or password; a 503 or a closed
connection usually means the Virtual Warehouse is suspended or starting. Wake it (any query
in Hue) before demos, or raise its auto-suspend timeout.

Data lake storage decision: PDFs are written through Cloudera's Hadoop file system client,
governed by Ranger and IDBroker, not with AWS keys. The demo writes to
`s3a://go01-demo/user/vishr/data/contracts-demo/raw/`; a private cloud deployment changes only the path
(`ofs://...` for Ozone).

Development setup: Cursor runs over SSH inside a Cloudera AI Workbench session, so live
checks (Impala, data lake, Mistral) run during the build. Config loads real env vars first, then
`/home/cdsw/.env` (gitignored) as a fallback for the SSH shell.

## 4. Repository layout (one Cloudera AI project, two Applications, one job)

Repository: https://github.com/SuperEllipse/cai-mistralstudio-mcp (root = `/home/cdsw` in
the Workbench project). Cursor commits locally; the owner pushes.

```
cai-mistralstudio-mcp/
  .cursor/rules/project.mdc     # Cursor rules (platform facts, style)
  .project-metadata.yaml        # Cloudera AI project definition (AMP-style)
  .env.example
  requirements.txt              # pinned
  Makefile
  README.md                     # runbook
  docs/DESIGN.md                # this file
  sql/                          # committed; runnable by hand in Hue / impala-shell
    ddl.sql                     # database, 5 tables, view
    seed_data.sql               # generated INSERTs for vendors + vendor_invoices
    sample_contract_meridian.sql  # optional: correct extraction rows for MDS-MSA-2024-017
    clear_contracts.sql         # demo reset: empty the 3 contract tables
    drop_all.sql                # remove everything
    checks.sql                  # verification queries with expected results
  common/
    config.py                   # env loading + validation (pydantic-settings or dataclass)
    impala.py                   # connect(role='reader'|'writer'), query(), execute_many()
    mistral_client.py           # Mistral(api_key, server_url=MISTRAL_URL)
  seed/
    generate.py  load.py  make_pdfs.py  main.py
    expected_answers.json       # generated
  sample_contracts/             # generated PDFs
  mcp_server/
    server.py                   # FastMCP v1 + static bearer auth middleware
    sql_guard.py                # read-only SQL guard
    start_mcp.py                # launcher (subprocess)
  agent/
    instructions.md             # agent system prompt
    setup_agent.py              # idempotent create-or-update; optional connector registration
    smoke_test.py               # asks the agent; checks tool.execution + expected total
  app/
    backend/
      main.py                   # FastAPI: API + serves frontend
      ingest/ storage.py ocr.py extract.py write.py models.py
    frontend/
      index.html  app.jsx  styles.css
      vendor/                   # react, react-dom, babel-standalone, marked (vendored)
    start_app.py                # launcher (subprocess uvicorn)
  scripts/
    check_connectivity.py       # Mistral, Impala reader/writer, data lake path, MCP URL
    vendor_frontend.sh          # downloads pinned frontend libs into app/frontend/vendor
  tests/                        # pytest, offline (mocks); live checks are scripts
```

Cloudera AI deployment:
- Job `seed-data`: `seed/main.py` (run once; `--reset` to rebuild), PBJ Workbench,
  Python 3.12 Standard, no Spark add-on.
- Application `iceberg-mcp` (subdomain `iceberg-mcp`, unauthenticated access ON):
  `mcp_server/start_mcp.py`, PBJ Workbench, Python 3.12 Standard, no Spark add-on.
- Application `contract-intel` (subdomain `contract-intel`, Workbench sign-in ON):
  `app/start_app.py`, PBJ Workbench, Python 3.12 Standard with the matching Spark 3.5.1
  add-on, which supplies `hdfs`.

## 5. Configuration (environment variables)

| Variable | Used by | Notes |
| --- | --- | --- |
| `IMPALA_HOST` | all | CDW Impala VW host from its JDBC URL |
| `IMPALA_PORT` | all | default 443 |
| `IMPALA_HTTP_PATH` | all | default `cliservice` |
| `IMPALA_READER_USER` / `IMPALA_READER_PASSWORD` | mcp_server | SELECT on `contracts_demo` |
| `IMPALA_WRITER_USER` / `IMPALA_WRITER_PASSWORD` | seed, app | ALL on `contracts_demo` |
| `IMPALA_DATABASE` | all | `contracts_demo` |
| `MCP_API_KEY` | mcp_server, agent setup | >= 32 chars (`openssl rand -hex 32`) |
| `MCP_PUBLIC_URL` | agent setup, checks | `https://iceberg-mcp.<domain>/mcp` |
| `MCP_MAX_ROWS` | mcp_server | default 500 |
| `MISTRAL_API_KEY` | app, agent | Connector scope: Private and shared connectors |
| `MISTRAL_URL` | app, agent | `https://api.mistral.cloudera-applied-ai.com` |
| `MISTRAL_AGENT_NAME` | agent, app | `contract-overbilling-analyst` |
| `MISTRAL_AGENT_ID` | app | printed by `agent/setup_agent.py` (app may also look it up by name) |
| `MISTRAL_CONNECTOR_NAME` | agent | `contracts_demo_mcp` |
| `MISTRAL_AGENT_MODEL` | agent | `mistral-large-4` |
| `MISTRAL_EXTRACT_MODEL` | app | default `mistral-medium-latest`; `mistral-large-4` remains selectable |
| `MISTRAL_EXTRACT_MODE` | app | default `split`; `single` remains selectable |
| `MISTRAL_OCR_MODEL` | app | `mistral-ocr-latest` |
| `CONTRACTS_RAW_PATH` | app | data lake folder for PDFs, e.g. `s3a://go01-demo/user/vishr/data/contracts-demo/raw/`. Private cloud: `ofs://<ozone-service>/<volume>/<bucket>/contracts-demo/raw/`. No cloud keys: access is the workload user via IDBroker + Ranger |
| `APP_PUBLIC_URL` | preflight only | optional deployed `contract-intel` base URL; when set, `make preflight` checks `/api/health` |
| `CDSW_APP_PORT` | Applications | injected by Cloudera AI; never set manually |

## 6. Data model (database `contracts_demo`, Iceberg v2, created through Impala)

```sql
CREATE DATABASE IF NOT EXISTS contracts_demo;

CREATE TABLE IF NOT EXISTS contracts_demo.vendors (
  vendor_id STRING, vendor_name STRING, category STRING, country STRING
) STORED AS ICEBERG TBLPROPERTIES ('format-version'='2');

CREATE TABLE IF NOT EXISTS contracts_demo.vendor_invoices (
  invoice_id STRING, line_no INT, vendor_id STRING, contract_ref STRING,
  invoice_date DATE, service_code STRING, description STRING,
  quantity DECIMAL(12,2), unit STRING, unit_rate_billed DECIMAL(14,2),
  line_amount DECIMAL(16,2), currency STRING
) STORED AS ICEBERG TBLPROPERTIES ('format-version'='2');

CREATE TABLE IF NOT EXISTS contracts_demo.contracts (
  contract_ref STRING, vendor_id STRING, vendor_name STRING, contract_type STRING,
  start_date DATE, end_date DATE, currency STRING, ceiling_value DECIMAL(18,2),
  payment_terms_days INT, source_pdf_path STRING,
  extracted_at TIMESTAMP, extraction_model STRING
) STORED AS ICEBERG TBLPROPERTIES ('format-version'='2');

CREATE TABLE IF NOT EXISTS contracts_demo.contract_rate_schedule (
  contract_ref STRING, service_code STRING, description STRING, unit STRING,
  agreed_rate DECIMAL(14,2), valid_from DATE, valid_to DATE, clause_ref STRING
) STORED AS ICEBERG TBLPROPERTIES ('format-version'='2');

CREATE TABLE IF NOT EXISTS contracts_demo.contract_clauses (
  contract_ref STRING, clause_ref STRING, clause_type STRING,
  page INT, clause_text STRING
) STORED AS ICEBERG TBLPROPERTIES ('format-version'='2');

CREATE VIEW IF NOT EXISTS contracts_demo.v_invoice_rate_variance AS
SELECT i.vendor_id, v.vendor_name, i.contract_ref, i.invoice_id, i.line_no,
       i.invoice_date, i.service_code, i.description, i.quantity, i.unit,
       i.unit_rate_billed, r.agreed_rate, r.clause_ref, i.line_amount, i.currency,
       CASE WHEN c.contract_ref IS NULL THEN 'NO_CONTRACT_ON_FILE'
            WHEN r.service_code IS NULL THEN 'NOT_IN_RATE_SCHEDULE'
            WHEN i.unit_rate_billed > r.agreed_rate THEN 'ABOVE_CONTRACT_RATE'
            WHEN i.unit_rate_billed < r.agreed_rate THEN 'BELOW_CONTRACT_RATE'
            ELSE 'OK' END AS variance_status,
       CASE WHEN r.agreed_rate IS NOT NULL
              THEN (i.unit_rate_billed - r.agreed_rate) * i.quantity
            WHEN c.contract_ref IS NOT NULL THEN i.line_amount
       END AS variance_amount
FROM contracts_demo.vendor_invoices i
JOIN contracts_demo.vendors v ON v.vendor_id = i.vendor_id
LEFT JOIN contracts_demo.contracts c ON c.contract_ref = i.contract_ref
LEFT JOIN contracts_demo.contract_rate_schedule r
  ON r.contract_ref = i.contract_ref
 AND r.service_code = i.service_code
 AND i.invoice_date BETWEEN r.valid_from AND r.valid_to;
```

Rules: positive `variance_amount` = overbilled money. `NOT_IN_RATE_SCHEDULE` counts the
full line. `NO_CONTRACT_ON_FILE` (before upload) carries no amount. Join key between
invoices and contracts is `contract_ref`, printed on the PDF and on every invoice line.
Escalated rates are separate rows with `valid_from`/`valid_to`; the view never computes
escalation.

Manual path: everything the seed job does to the database is also available as committed
SQL files in `sql/` (see section 4), so the tables and data can be created by hand in Hue
or impala-shell without Python. The SQL files are generated from the same deterministic
data, so both paths give identical tables and the same USD 264,300 answer.

Write path: seed job and app use the writer user through Impala (`INSERT ... VALUES`,
`DELETE` on Iceberg v2). Alternative if Impala writes are blocked: Spark in Cloudera AI
writing the same Iceberg tables; the read path (MCP) stays on Impala.

## 7. Synthetic data and the planted answer

Operator (buyer): Northwind Energy Upstream Ltd. Currency USD. Deterministic (`random.seed(42)`).

| Vendor | vendor_id | Category | Contract | Term |
| --- | --- | --- | --- | --- |
| Meridian Drilling Services | V001 | Drilling contractor | `MDS-MSA-2024-017` | 2024-07-01 to 2026-06-30 |
| Halden Subsea Inspection | V002 | Subsea inspection | `HSI-SA-2024-031` | 2024-09-01 to 2026-08-31 |
| Coastline Marine Logistics | V003 | Supply vessels | `CML-FA-2025-004` | 2025-01-01 to 2026-12-31 |

Meridian Schedule B (Year 2 = Year 1 + 5%, effective 2025-07-01, clause 7.3):

| Code | Description | Unit | Year 1 (to 2025-06-30) | Year 2 (from 2025-07-01) |
| --- | --- | --- | --- | --- |
| DR-OPS | Rig operating day rate | day | 36,000.00 | 37,800.00 |
| DR-STBY | Rig standby rate | day | 28,800.00 | 30,240.00 |
| DR-MOB | Mobilization | lump sum | 450,000.00 (whole term, month 1 only) | — |
| CRW-OT | Crew overtime | hour | 185.00 | 194.25 |
| MUD-LOG | Mud logging | day | 2,400.00 | 2,520.00 |

Extraction of this table must give **9 rate rows** (DR-MOB once, 4 codes × 2 periods).

V002 and V003: 4–5 invented service codes each, two rate periods, billed correctly (controls).

Planted Meridian overbilling (total **USD 264,300**):

| # | Pattern | Invoices | Calculation | USD | Clause |
| --- | --- | --- | --- | --- | --- |
| P1 | Year 2 rate applied 3 months early | Apr, May, Jun 2025 | DR-OPS 28+29+27 = 84 days × (37,800 − 36,000) | 151,200 | 7.3 Escalation |
| P2 | Standby days billed at operating rate | Nov 2025 (6 days), Feb 2026 (4 days) | DR-STBY 10 days × (37,800 − 30,240) | 75,600 | 8.4 Standby |
| P3 | Charge not in contract | Jan, Feb, Mar 2026 | `FUEL-SUR` "Fuel surcharge" 3 × 12,500 | 37,500 | 8.2 Invoicing |

Volumes: one invoice per vendor per month in term, capped at 2026-11-30 (no future-dated
invoices; Meridian: 24, Jul 2024–Jun 2026), 3–6 lines each: 335 lines in total as loaded
(verified 30 Nov 2026; latest invoice 2026-11-15). Invoice ids like `INV-V001-2025-04`.
`seed/expected_answers.json`: overall total, per pattern, per invoice.

Contract PDFs (`reportlab`, 6–8 pages each, `sample_contracts/<contract_ref>.pdf`):
title, parties, contract number, term; clauses 1 Definitions, 5 Term, 7 Rates and
Compensation, 7.3 Escalation (Year 2 rates apply only from the stated date), 8.2 Invoicing
(only Schedule B rates may be charged; any other charge requires a signed Change Order),
8.4 Standby (standby days billed at the Standby Rate), 12 Audit Rights (Operator may recover
overpayments identified within 24 months); Schedule B as a real table. 2–4 paragraphs of
realistic legal prose per clause.

## 8. MCP server (`mcp_server/`)

Inspired by github.com/odog96/iceberg-mcp-server (Impala, Cloudera AI Application), but a
small standalone implementation with one auth mode.

- FastMCP v1, Streamable HTTP at `/mcp`, `stateless_http=True`, DNS rebinding protection off.
- Static bearer auth as ASGI middleware around `mcp.streamable_http_app()`: accept
  `Authorization: Bearer <MCP_API_KEY>` or `X-API-Key: <MCP_API_KEY>`, compare with
  `hmac.compare_digest`; otherwise 401 JSON. Refuse to start if the key is < 32 chars.
  `GET /healthz` returns 200 without auth (for checks; reveals nothing).
- Served by uvicorn on `127.0.0.1:$CDSW_APP_PORT` from `server.py`; `start_mcp.py` is the launcher.
- Connects to Impala as the **reader** user directly (no impersonation).
- Tools (keep descriptions precise; the agent reads them):
  - `get_schema()`: tables and views in `contracts_demo` with columns and types, plus a
    one-line description of each object (hardcoded descriptions dict).
  - `execute_query(query: str)`: one read-only statement; returns JSON
    `{columns, rows, row_count, truncated}`; max `MCP_MAX_ROWS` rows.
- `sql_guard.py`: strip comments; reject multiple statements; allow only statements starting
  with SELECT, WITH, SHOW, DESCRIBE; reject keywords INSERT, UPDATE, DELETE, MERGE, DROP,
  CREATE, ALTER, TRUNCATE, INVALIDATE, REFRESH, COMPUTE, GRANT, REVOKE, SET, UPSERT, LOAD
  outside string literals. Defence in depth only: the reader user's Ranger policy is the real control.
- Log each call: tool, SQL (truncated), row count, duration. Never log keys.

## 9. Mistral agent (`agent/`)

- Connector `contracts_demo_mcp`: URL `MCP_PUBLIC_URL`, header credential
  `Authorization: Bearer <MCP_API_KEY>`, visibility workspace. Register it in the Studio
  console (proven path), or with `setup_agent.py --register-connector` (SDK
  `beta.connectors.create` + credentials `{"headers": {"Authorization": "Bearer ..."}}`;
  if the SDK call fails, print the manual console steps and exit non-zero).
- Agent `contract-overbilling-analyst`, model `MISTRAL_AGENT_MODEL`, tools
  `[{"type": "connector", "connector_id": MISTRAL_CONNECTOR_NAME}]`, instructions from
  `agent/instructions.md`, `completion_args.temperature = 0`.
- `setup_agent.py` is idempotent: find the agent by name; update it if found, else create;
  print the id. Never create duplicates.
- `smoke_test.py`: asks "List the tables you can see" and the overbilling question; prints
  every output entry; passes if a `tool.execution` entry exists and (after the Meridian
  contract is loaded) the answer contains 264,300.

`agent/instructions.md`:

```text
You are a contract compliance analyst for the contracts department of Northwind Energy
Upstream Ltd, an Oil & Gas operator. You check vendor invoices against contract terms.

Data access: use the Cloudera execute_query tool. The standard billing schema is already
known:
- contracts_demo.v_invoice_rate_variance has vendor_id, vendor_name, contract_ref,
  invoice_id, invoice_date, service_code, description, quantity, unit, unit_rate_billed,
  agreed_rate, clause_ref, currency, variance_status and variance_amount.
- contracts_demo.contract_clauses has contract_ref, clause_ref, clause_type, page and
  clause_text.
- contracts_demo.contracts has one header row per contract.

Rules:
- Only state numbers that come from a query result. Always show currency (USD).
- Scope every query to the vendor and date range the user requested. Never query unrelated
  vendors unless the user asks for a comparison.
- For a normal billing question, make at most three execute_query calls. Never repeat an
  equivalent query.
- Do not call get_schema for billing or contract questions. Call it at most once only after
  execute_query fails because a table or column name is unknown.
- Vendor names in questions may be shortened. In the first query use one case-insensitive
  contains predicate with the distinctive supplied words, rather than trying an exact name
  first.
- First run one summary query against v_invoice_rate_variance over all relevant rows. Return
  exactly one row per vendor/contract/currency with COUNT(DISTINCT invoice_id), COUNT(*),
  MIN(invoice_date), MAX(invoice_date), the count of NO_CONTRACT_ON_FILE rows, and
  SUM(CASE WHEN variance_amount > 0 THEN variance_amount ELSE 0 END). Do not group this
  first query by status, service_code or clause_ref, and never calculate totals yourself
  by adding grouped values. This result must establish contract presence and total positive
  variance. Do not run separate validation, all-vendor, contract-header or invoice-list
  queries unless the user explicitly requests those details.
- If the relevant rows are NO_CONTRACT_ON_FILE, say the contract has not been uploaded yet,
  and stop.
- If total positive variance is zero, answer concisely and stop. Do not query clauses,
  contract headers or other vendors unless explicitly requested.
- If positive variance exists, run one grouped detail query for only rows where
  variance_amount > 0, returning status, service code, clause reference, invoice ids and
  summed positive amount. Then run exactly one contract_clauses query for that contract
  with clause_type IN ('rates', 'escalation', 'standby', 'invoicing', 'audit_rights') so
  it covers all findings and recovery rights. Stored clause_ref values are full labels such
  as "7.3 Escalation", so never compare clause_ref to a short value such as "7.3" and never
  retry the clause query with a different text predicate.
- Impala supports GROUP_CONCAT(DISTINCT invoice_id) for this task. Do not put ORDER BY or
  SEPARATOR inside GROUP_CONCAT; those variants fail and cause unnecessary retries.
- Answer format: one-line total; a markdown table by pattern (status, service code,
  invoices, amount); the clause for each pattern; one recommended action.
- Never write SQL that changes data.
```

## 10. Web app (`app/`)

Backend: FastAPI, one process, serves the API and the static frontend.

| Method | Path | Behaviour |
| --- | --- | --- |
| GET | `/api/health` | checks Impala (writer), Mistral (`/v1/models`), data lake (`hdfs dfs -ls CONTRACTS_RAW_PATH`), agent id; each `{ok, detail}` |
| GET | `/api/contracts` | contracts currently loaded (`contract_ref, vendor_name, start_date, end_date, extracted_at`) |
| POST | `/api/contracts/upload` | accept the multipart PDF, enqueue ingestion, and return `{job_id}` immediately |
| GET | `/api/contracts/jobs/{job_id}` | return `{stage, timings, result?, error?}`; `result` contains `storage_uri, extraction, warnings, pages` when ready |
| POST | `/api/contracts/{job_id}/confirm` | body = (possibly edited) extraction → validate and resolve vendor id again → delete + insert for that `contract_ref` → `{rows_written, extraction, warnings}` |
| POST | `/api/ask` | `{question, conversation_id?}` → enqueue an agent conversation and return `{job_id}` immediately |
| GET | `/api/ask/jobs/{job_id}` | return `{stage, timings, result?, error?}`; `result` contains `{answer_markdown, conversation_id, tool_calls: [{name, arguments, sql?}]}` when ready |

Ingestion details:
- `storage.py`: write the PDF to a temp file, then
  `hdfs dfs -put -f <tmp> $CONTRACTS_RAW_PATH<contract_ref or upload_id>.pdf` via
  `subprocess.run([...], check=True, capture_output=True, timeout=120)` (list args, never a
  shell string); `hdfs dfs -mkdir -p` the folder once. This uses Cloudera's data lake access
  (workload identity, IDBroker, Ranger), the same as Spark; no cloud keys, no boto3. The same
  code works with `ofs://` on private cloud. Requires the Hadoop client in the runtime
  (Cloudera AI Spark add-on) for the session, job and `contract-intel` Application.
  The Application runs as the user who created it, so `CONTRACTS_RAW_PATH` must be writable
  by that user (the demo uses the owner's home folder `/user/<user>/...`).
  Verified 30 Nov 2026: put/ls/rm on the demo path works from a session with the Spark
  add-on. Each `hdfs dfs` call takes about 5-8 s (JVM start + Knox/IDBroker), so use one
  `-put` per upload (no separate -ls/-mkdir on the hot path; mkdir once at startup), a 120 s
  timeout, and ignore the harmless WARN lines (MetricsConfig, establish.timeout) in stderr.
- `ocr.py`: `client.ocr.process(model=MISTRAL_OCR_MODEL, document={"type": "document_url",
  "document_url": "data:application/pdf;base64,<b64>"})` → list of `(page_index, markdown)`.
- `extract.py`: `client.chat.complete(model=MISTRAL_EXTRACT_MODEL, temperature=0,
  response_format=<json_schema from Pydantic models>)`. `MISTRAL_EXTRACT_MODE=single`
  requests the complete extraction in one call; `split` runs header + rate rows and clauses
  as two parallel calls and merges their validated results. Both modes remain selectable;
  the benchmarked default model and mode are recorded below. One row per service code per rate
  period; lump sums valid for the whole term; clauses of types escalation, invoicing,
  standby, audit_rights, term, rates with verbatim text and page. Retry once with the
  validation error. Warnings: no rates, overlapping periods, valid_from > valid_to,
  missing contract_ref.
- Vendor ids are governed data, not trusted model output. After extraction for review, and
  again immediately before save, query `contracts_demo.vendors` by case-insensitive
  `vendor_name`: prefer one exact match, otherwise accept one contains match. On one match,
  replace `extraction.header.vendor_id` so the review UI displays an editable resolved id.
  On zero or multiple matches, retain the extracted value and append a warning.
- `jobs.py`: a small thread pool owns an in-memory job store and writes every transition to
  `./uploads/<job_id>.json`. A job progresses `storing -> ocr -> extracting -> ready`, or
  `failed`, with UTC timestamps and elapsed seconds for each completed stage. The request
  thread only validates/copies the upload and enqueues the work.
- Agent questions use the same bounded background-job pattern because the representative
  full overbilling answer took 34.706 seconds in the live step 5 check, over the 30-second
  Workbench proxy threshold. The UI polls every 2 seconds; ask jobs progress
  `answering -> ready`, or `failed`, and include elapsed seconds.
- `write.py`: writer user; `DELETE FROM` the 3 contract tables `WHERE contract_ref = ...`,
  then batched `INSERT`. All values through parameter binding / a tested escaper; no raw
  f-string SQL.

Extraction benchmark (30 Nov 2026, Meridian structured-extraction stage only, two runs
each; OCR excluded):

| Model and mode | Run 1 | Run 2 | Mean | 9 rate rows exact |
| --- | ---: | ---: | ---: | --- |
| `mistral-large-4`, `single` | 184.613 s | 158.318 s | 171.466 s | yes |
| `mistral-medium-latest`, `single` | 9.189 s | 9.341 s | 9.265 s | yes |
| `mistral-medium-latest`, `split` | 6.221 s | 5.074 s | 5.648 s | yes |

The medium split option is the default. After making the lump-sum period rule explicit,
it produced exact rate counts 9 / 10 / 10 with no warnings on Meridian, Halden and
Coastline respectively (validation extraction times 5.561 / 6.132 / 5.624 seconds).

Frontend: React 18 without a build step (UMD + Babel standalone, vendored in
`app/frontend/vendor/`, no CDN at runtime), plus `marked` for rendering answers.
- Header "Contract Intelligence · Cloudera × Mistral"; health dots (Impala, Mistral, Data lake, Agent).
- Tab **Upload contract**: drag-and-drop PDF → step indicator (Storing in data lake → Reading
  with Mistral OCR → Extracting terms with Mistral Medium) → review panel: header fields,
  editable rate table, clauses (collapsible), warnings → **Confirm and save to Iceberg** →
  success with row counts; list of loaded contracts.
- Tab **Ask your data**: chat thread; three suggested questions ("How much has Meridian
  Drilling overbilled us against the contract rates?", "Which invoices are affected and
  why?", "Which contract clauses let us recover the overpayment?"); answers as markdown;
  under each answer a collapsible "How the agent got this" listing tool calls and SQL;
  "New conversation" button.
- Plain CSS, clean and professional; no UI framework.

### OCR source confidence (2026-12-10)

The OCR-confidence feature retains both extraction modes and the local ingestion job
runner. `ocr_document()` requests `include_blocks=True` and block confidence, preserves
source text, model, bounds, and average/minimum content scores, and assigns page-local
block identifiers. `ocr_pdf()` remains a page-markdown compatibility helper.

Header, rate, and clause schemas carry optional `evidence` entries: field name, derived
flag, and page/block/quote references. Extraction receives source markers inserted into
matching OCR text; the complete page text is preserved without duplicating block content.
Unaligned blocks remain unmarked. The backend validates source IDs and quotes, then uses
the lowest average content confidence across all cited blocks. Invalid references,
duplicate field evidence, or any missing source score produce unknown confidence. Scores
must be finite and in [0, 1]; no model-generated confidence or guessed score rescaling.

The job result contains separate `confidence` and `ocr` metadata in its local JSON
snapshot. Existing Iceberg writes still select explicit data columns. Governed vendor ID
resolution removes OCR evidence for that ID. The frontend excludes evidence metadata from
editable header fields, renders green/orange/red source-confidence bars (defaults
0.95/0.80 thresholds), and uses grey for unavailable or analyst-edited values. Derived
values are labeled; source recognition is explicitly not interpretation accuracy.
Edited field evidence is removed from the confirmation payload. Removing a rate row also
removes its UI confidence/original-value entry, maintaining alignment.

This feature requires compatible OCR 4+ block capabilities on the configured endpoint.
No live validation or tests were run during implementation. See README for the manual
test checklist and `docs/UPGRADE_PLAN.md` for later workflow orchestration work.

## 11. Acceptance (definition of done)

1. `pytest` passes offline (generator totals 151,200 / 75,600 / 37,500 / 264,300; SQL guard;
   auth middleware; extraction schema; escaper).
2. `python scripts/check_connectivity.py` passes in a Workbench session.
3. Seed job done: the view returns only `NO_CONTRACT_ON_FILE` before any upload; 3 PDFs exist.
4. `curl -i $MCP_PUBLIC_URL` → 401; with the bearer key, MCP Inspector lists 2 tools.
5. Studio connector lists the tools; `agent/setup_agent.py` prints an agent id.
6. App: asking before upload → "no contract on file"; upload Meridian PDF → 9 rate rows →
   confirm → ask → USD 264,300 split 151,200 / 75,600 / 37,500 with clauses 7.3, 8.4, 8.2;
   same total in 5 consecutive runs; control vendors show no overbilling.

## 12. Deployment and final verification

`.project-metadata.yaml` defines PBJ Workbench Python 3.12 Standard for all entities.
The dependency job, `seed-data`, and `iceberg-mcp` use no Spark add-on.
`contract-intel` alone uses the matching Spark 3.5.1 add-on for the Hadoop CLI.
`iceberg-mcp` sets `bypass_authentication: true` and enforces `MCP_API_KEY`; the web app
keeps Workbench sign-in enabled. A new project may import the metadata from git; an
existing project creates the same job and Applications manually. Connector registration
and agent setup happen after the MCP public URL exists.

Before every demo, `make preflight` runs connectivity, SQL-path verification, the
table-only agent smoke test, MCP health, optional app health, then `make demo-reset`.
The reset verifies contract tables at 0/0/0, warms Impala, and reports
`Demo ready: no contract on file`.

Final verified figures (30 Nov 2026):
- 335 deterministic invoice lines and USD 264,300 planted Meridian overbilling.
- Structured extraction means: 171.466 s (`mistral-large-4`, single), 9.265 s
  (`mistral-medium-latest`, single), and 5.648 s (`mistral-medium-latest`, split).
- Final three-contract split extraction timings: 5.561 s Meridian, 6.132 s Halden,
  5.624 s Coastline, with exact 9/10/10 rate rows and no warnings.
- Representative full agent ask latency: 34.706 s; the asynchronous ask-job API avoids
  the Workbench proxy's 30-second request threshold.
