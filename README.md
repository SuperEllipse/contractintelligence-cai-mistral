# Contract Intelligence: Cloudera + Mistral

This demo lets a contracts analyst upload a vendor PDF, review terms extracted by
Mistral, save approved terms to governed Iceberg tables, and ask a Mistral Studio agent
to compare invoices with those terms.

## Architecture

The `contract-intel` Cloudera AI Application starts a durable Mistral ingestion workflow.
Its Cloudera worker stores uploaded PDFs in the Ranger-governed data lake with `hdfs dfs`,
sends the PDF to Mistral OCR, and uses Mistral Medium to
extract structured headers, rate periods, and clauses. Confirmed data is written through
Impala to Iceberg.

The Mistral agent uses a custom connector to call the `iceberg-mcp` Application. That
server exposes two read-only tools backed by an Impala reader identity:
`get_schema` and `execute_query`. Workbench authentication is disabled only for this
Application; a separate 32-character-or-longer `MCP_API_KEY` protects `/mcp`.
The analyst-facing `contract-intel` Application keeps Workbench sign-in enabled.

```mermaid
flowchart LR
    subgraph USER["Contracts analyst"]
        BROWSER["Browser<br/>Workbench sign-in"]
    end

    subgraph CAI["Cloudera AI Workbench"]
        APP["contract-intel Application<br/>React + FastAPI"]
        INGEST["Ingestion worker<br/>store → OCR → extract → publish"]
        SEED["seed-data job<br/>vendors + invoice lines"]
        MCP["iceberg-mcp Application<br/>FastMCP: get_schema + execute_query"]
    end

    subgraph LAKEHOUSE["Cloudera data lakehouse"]
        GOVERN["SDX governance<br/>Workload identity + IDBroker + Ranger"]
        RAW[("Raw contract PDFs<br/>CONTRACTS_RAW_PATH")]
        IMPALA["CDW Impala virtual warehouse<br/>LDAP reader + writer identities"]
        ICEBERG[("Governed Iceberg tables<br/>vendors · invoices · contracts<br/>rates · clauses · variance view")]
    end

    subgraph MISTRAL["Mistral AI suite / Studio"]
        OCR["Mistral OCR"]
        EXTRACT["Mistral Medium<br/>structured extraction"]
        AGENT["Contract compliance agent<br/>Mistral Studio"]
        CONNECTOR["Custom MCP connector<br/>contracts_demo_mcp"]
        WORKFLOW["Mistral Workflow<br/>durable stages + approval"]
    end

    BROWSER -->|"1 · Upload contract PDF"| APP
    APP -->|"Upload ID / status / approval"| WORKFLOW
    WORKFLOW -->|"Activities"| INGEST
    INGEST -->|"2 · hdfs dfs -put<br/>workload identity"| GOVERN
    GOVERN --> RAW
    INGEST -->|"3 · PDF data URL"| OCR
    OCR -->|"Page markdown"| EXTRACT
    EXTRACT -.->|"Structured terms for review"| APP
    APP -.->|"Header · rates · clauses"| BROWSER
    BROWSER -->|"4 · Confirm approved terms"| APP
    APP -->|"Impala writer<br/>DELETE + INSERT"| IMPALA
    SEED -->|"Impala writer<br/>seed reference data"| IMPALA
    IMPALA <--> ICEBERG
    GOVERN -.->|"Ranger authorization"| IMPALA

    BROWSER -->|"5 · Ask contract question"| APP
    APP -->|"Mistral Conversations API"| AGENT
    AGENT -->|"Tool call:<br/>contracts_demo_mcp_execute_query"| CONNECTOR
    CONNECTOR -->|"6 · HTTPS /mcp<br/>Bearer MCP_API_KEY"| MCP
    MCP -->|"Read-only SQL<br/>Impala reader"| IMPALA
    IMPALA -.->|"Governed query rows"| MCP
    MCP -.->|"tool.execution result"| CONNECTOR
    CONNECTOR -.-> AGENT
    AGENT -.->|"7 · Answer with totals,<br/>invoices and clauses"| APP
    APP -.-> BROWSER
```

The upper path ingests and governs contract data; the lower path answers questions without
copying Iceberg data into Mistral. Mistral receives only the document sent for OCR/extraction
and the bounded SQL results returned through the MCP connector.

The repository creates one no-Spark seed job and three Applications:

- `seed-data`: PBJ Workbench, Python 3.12, Standard, no Spark add-on.
- `iceberg-mcp`: PBJ Workbench, Python 3.12, Standard, no Spark add-on,
  unauthenticated Workbench route.
- `contract-intel`: PBJ Workbench, Python 3.12, Standard, Spark 3.5.1 add-on,
  Workbench sign-in enabled. Spark itself is not used; its add-on supplies `hdfs`.
- `contract-ingest-worker`: the same Spark-enabled runtime and Workbench sign-in;
  runs Mistral Workflow activities in the shared project.

Ingestion now uses a durable Mistral Workflow. See [workflow deployment and recovery](docs/WORKFLOWS.md)
and the [TODO list](docs/TODO.md).

## Prerequisites

1. A Cloudera AI Workbench project and permission to create jobs and Applications.
2. A CDW Impala Virtual Warehouse. Keep it running for the demo and note its host from
   the JDBC URL.
3. A reader workload user with `SELECT` on `contracts_demo`, and a writer workload user
   with `ALL` on that database plus permission to create it. Use workload user names
   (for example the value of `HADOOP_USER_NAME`) and workload passwords.
4. A Ranger-writable data lake folder for the Application owner, such as
   `s3a://go01-demo/user/<workload-user>/data/contracts-demo/raw/`. Private cloud can
   use `ofs://<service>/<volume>/<bucket>/contracts-demo/raw/`. No cloud keys are used.
5. A Mistral API key with the **Private and shared connectors** scope.
6. Workbench Site Administration must permit unauthenticated Applications.
7. A connector secret generated with `openssl rand -hex 32`.
8. Mistral Workflows with SDK v4-compatible event routes, a persistent shared project,
   and a unique `MISTRAL_INGEST_DEPLOYMENT` for the web app and its worker.

## Configuration

Project environment variables are inherited by jobs and Applications. Secrets have no
committed defaults.

| Variable | Default | Purpose |
| --- | --- | --- |
| `IMPALA_HOST` | empty | CDW Impala Virtual Warehouse host |
| `IMPALA_PORT` | `443` | Impala HTTPS port |
| `IMPALA_HTTP_PATH` | `cliservice` | Impala HTTP transport path |
| `IMPALA_READER_USER` | empty | MCP read-only workload user |
| `IMPALA_READER_PASSWORD` | empty | MCP reader workload password |
| `IMPALA_WRITER_USER` | empty | Seed/app writer workload user |
| `IMPALA_WRITER_PASSWORD` | empty | Writer workload password |
| `IMPALA_DATABASE` | `contracts_demo` | Demo Iceberg database |
| `MCP_API_KEY` | empty | Connector bearer secret, minimum 32 characters |
| `MCP_PUBLIC_URL` | empty | Deployed `iceberg-mcp` URL ending in `/mcp` |
| `MCP_MAX_ROWS` | `500` | Maximum rows per MCP query |
| `MISTRAL_API_KEY` | empty | Mistral API secret with connector scope |
| `MISTRAL_URL` | `https://api.mistral.cloudera-applied-ai.com` | Mistral API base |
| `MISTRAL_AGENT_NAME` | `contract-overbilling-analyst` | Idempotent agent name |
| `MISTRAL_AGENT_ID` | empty | Agent ID after setup; name lookup is the fallback |
| `MISTRAL_CONNECTOR_NAME` | `contracts_demo_mcp` | Studio connector name |
| `MISTRAL_AGENT_MODEL` | `mistral-large-4` | Agent model |
| `MISTRAL_EXTRACT_MODEL` | `mistral-medium-latest` | Extraction model |
| `MISTRAL_EXTRACT_MODE` | `split` | Parallel header/rates and clauses extraction |
| `MISTRAL_OCR_MODEL` | `mistral-ocr-latest` | OCR model |
| `MISTRAL_INGEST_DEPLOYMENT` | empty | Required worker deployment name; identical on the web app and worker |
| `CONTRACTS_RAW_PATH` | `s3a://go01-demo/user/<workload-user>/data/contracts-demo/raw/` | Writable PDF folder; replace the placeholder and keep the trailing slash |
| `APP_PUBLIC_URL` | empty | Optional deployed app base URL checked by preflight |
| `CDSW_APP_PORT` | platform supplied | Application listen port; do not set manually |

For an SSH session, copy `.env.example` to `/home/cdsw/.env` and fill the same values.
Real environment variables take precedence.

## Deploy

### New project from git

1. Push this repository to a Git host reachable by Workbench.
2. Create a project from the git URL and enable the AMP/import tasks in
   `.project-metadata.yaml`. For a private repository, provide the Git credential in
   Workbench.
3. Enter the project environment variables during import. Replace the workload-user
   placeholder in `CONTRACTS_RAW_PATH`.
4. Confirm the generated entities and runtimes. The install and seed jobs and
   `iceberg-mcp` have no add-on. `contract-intel` has the Spark 3.5.1 add-on.
5. Confirm `iceberg-mcp` has **Enable Unauthenticated Access** on and
   `contract-intel` has it off. The metadata sets `bypass_authentication` accordingly.

### Existing project

1. Pull or upload the repository and set the environment variables under
   **Project Settings → Advanced → Environment Variables**.
2. Run `make install` in a session.
3. Create and run job `seed-data` with script `seed/main.py`, PBJ Workbench,
   Python 3.12 Standard, and no Spark add-on.
4. Create the MCP Application, the ingestion worker, and the web Application as described
   below and in `docs/WORKFLOWS.md`. Start the worker before testing uploads.

In either path, open a configured session and run:

```bash
make test
make check
```

`make check` verifies Mistral models, both Impala identities, data lake
mkdir/put/list/remove, and the deployed MCP endpoint when `MCP_PUBLIC_URL` is set.

## Manual setup with SQL only

Hue executes only the statement under the cursor unless all text is selected. For every
file below, open it in Hue, press **Select All**, then Run.

1. Run all of `sql/ddl.sql`.
2. Run all of `sql/seed_data.sql`.
3. Run all of `sql/checks.sql`. Before a contract is loaded, all 335 invoice lines are
   `NO_CONTRACT_ON_FILE`.
4. Optional: run all of `sql/sample_contract_meridian.sql` to test the agent without
   upload/OCR, then run all of `sql/checks.sql` again.
5. Run all of `sql/clear_contracts.sql` before a demo.
6. Use `sql/drop_all.sql` only to remove the complete demo schema.

The same path is available from a configured Workbench session:

```bash
make sql FILE=sql/ddl.sql
make sql FILE=sql/seed_data.sql
make verify-sql
```

`make verify-sql` loads the sample contract, verifies USD 264,300 and both control
vendors, and clears the three contract tables in a `finally` cleanup.

## Deploy the MCP Application

Create Application `iceberg-mcp`:

- script: `mcp_server/start_mcp.py`
- subdomain: `iceberg-mcp`
- runtime: PBJ Workbench, Python 3.12, Standard, no Spark add-on
- unauthenticated access: **ON**

Set `MCP_PUBLIC_URL` to its public URL with `/mcp`, for example
`https://iceberg-mcp.<workbench-domain>/mcp`, restart the Application, and check:

```bash
curl -i "$MCP_PUBLIC_URL"                       # expected 401
curl -i "${MCP_PUBLIC_URL%/mcp}/healthz"        # expected 200
```

The 401 is expected: it proves the Workbench proxy passed the request to the server and
the server's bearer middleware rejected the missing connector key.

## Register the connector and agent

In Mistral Studio, open **Connectors**, create a custom MCP connector, and set:

- name: the value of `MISTRAL_CONNECTOR_NAME` (`contracts_demo_mcp`)
- URL: the value of `MCP_PUBLIC_URL`
- authentication header: `Authorization: Bearer <MCP_API_KEY>`
- visibility: shared workspace

Connect it and verify that `get_schema` and `execute_query` appear. The equivalent SDK
path is:

```bash
python agent/setup_agent.py --register-connector
```

Create or update the agent idempotently:

```bash
python agent/setup_agent.py
```

Copy the printed `MISTRAL_AGENT_ID` into the project environment, then run:

```bash
python agent/smoke_test.py --tables-only
```

The smoke test passes only when the table question produces a `tool.execution`.

## Deploy the contract-intel Application

Create Application `contract-intel`:

- script: `app/start_app.py`
- subdomain: `contract-intel`
- runtime: PBJ Workbench, Python 3.12, Standard
- add-on: Spark 3.5.1 for CDP 7.2.18 (select the matching label installed in your
  Workbench); this supplies the Hadoop CLI
- unauthenticated access: **OFF** (Workbench sign-in stays on)
- resources: 2 vCPU and 4 GiB memory

Make sure the worker owner can write `CONTRACTS_RAW_PATH` and access Impala. Start
`contract-ingest-worker` as described in `docs/WORKFLOWS.md`; use the same deployment name
on both Applications. Restart after setting `MISTRAL_AGENT_ID`. Open `/api/health` and
require all five checks—Impala, Mistral, data lake, agent, and ingestion—to be healthy.
Set `APP_PUBLIC_URL` to the Application's public
base URL if preflight should check it.

## OCR confidence indicators

New uploads request OCR word-level recognition confidence and original text offsets. The
extraction includes page/block references and verbatim supporting quotes; the backend
checks those references against the OCR result rather than accepting confidence invented
by the extraction model. The schema requires exactly one evidence entry per field;
incomplete evidence fails validation and uses the existing correction retry instead of
silently defaulting to an empty list. Unsupported fields may explicitly have no sources
and remain grey. Header fields, rate cells, and clause text show a small left bar:

- **Green:** source confidence at least 0.95.
- **Orange:** source confidence at least 0.80 but below 0.95.
- **Red:** source confidence below 0.80.
- **Grey:** missing/unverified evidence, missing scores, governed vendor IDs, or edited values.

The score is the **lowest confidence of the words matching the actual field value**
inside its cited quote, not a per-field correctness probability. Blocks identify source
locations only; their average scores are not used. Copied values must occur uniquely
within the quote, with numeric formatting and common English date formats normalized.
Ambiguous values, incomplete word coverage, and missing word scores stay grey. Hover or
focus the field (or click its bar) for an immediate evidence panel containing only the
OCR confidence percentage and matched source words with their page numbers; press
Escape to dismiss it. The panel is
rendered outside scrollable tables so it is not clipped;
the same description is available to assistive technology. Derived
values are labeled **Derived** because recognizing source text does not validate a
calculation or contract interpretation; their score covers the cited input words instead
of a value that may not be printed. Clause-text confidence requires the concatenated
citations to match the extracted text, then scores those cited words. Analyst edits are labeled **Edited** and their
original source references are cleared from that field's evidence before confirmation.
Vendor IDs looked up in the vendor master are labeled **Resolved**, not **Derived**.

Optional project variables `OCR_CONFIDENCE_ORANGE_THRESHOLD` and
`OCR_CONFIDENCE_GREEN_THRESHOLD` override the defaults. They must satisfy
`0 <= orange < green <= 1`; the existing defaults are not calibrated for word scores.
Calibrate them against representative documents.
The configured OCR model and endpoint must support `include_blocks=True` and
`confidence_scores_granularity="word"`. Missing response scores
produce grey indicators; a server that rejects these request parameters fails ingestion
rather than silently pretending confidence is available.

The ingestion job's `result` includes `confidence` (header/rates/clauses with matched
words and offsets) and `ocr_model`. Full page text and word scores are stored in local
workflow checkpoints (or the debug script's output), not returned in the app job result.
Cited excerpts and source bounds are retained in content-addressed review artifacts under
`uploads/`; protect those files as sensitive contract data. Workflow orchestration now
replaces the local ingestion thread pool without changing the Iceberg schema.
The `single` and `split` extraction modes are both retained. Source markers
are inserted into matching OCR text without sending a second copy of it within a request;
unaligned blocks do not receive invented source links.

### Manual confidence test

1. Deploy this branch, install the updated requirements, and start the ingestion worker
   before restarting `contract-intel`; no database migration is required.
2. Upload a **new** sample PDF. Old jobs do not contain the new evidence metadata.
3. Check header/rate bars and expand a clause. Hover a colored bar to inspect its source.
4. Check that derived dates are labeled and the governed vendor ID is grey.
5. Edit a value: its bar should become grey and show **Edited**. Remove a rate row:
   remaining bars should stay associated with the correct rows.
6. Confirm the extraction and verify the existing save behavior still works.
7. If every bar is grey, inspect `ocr.pages[].words[]` in the local
   `uploads/ocr-debug.json` debug artifact and
   `result.confidence` in the upload job response to distinguish missing upstream scores
   from missing/unverified extraction evidence. Do not share full contract responses
   publicly.

Offline coverage is provided in `tests/test_ocr_confidence.py`, but was not executed
during implementation at the user's request.

## Demo runbook

Run this immediately before every demo:

```bash
make preflight
```

It runs connectivity checks, the live SQL verification, the agent table-only smoke test,
MCP `/healthz`, optional app `/api/health`, and finally `make demo-reset`. It prints one
PASS/FAIL table and leaves contract tables at 0/0/0 with the Impala warehouse warmed.
The last line from a direct reset is `Demo ready: no contract on file`.

Demo sequence:

1. Before upload, open **Ask your data** and ask: “How much has Meridian Drilling
   overbilled us against the contract rates?” The answer must say no contract is on file.
2. Open **Upload contract** and upload
   `sample_contracts/MDS-MSA-2024-017.pdf`.
3. Wait for storage, OCR, and extraction. Review the header, exactly 9 rate rows, clauses,
   and warnings.
4. Click **Confirm and save to Iceberg**.
5. Ask the overbilling question again. Expect USD 264,300: USD 151,200 early escalation,
   USD 75,600 standby billed at operating rate, and USD 37,500 fuel surcharge.
6. Ask “Which invoices are affected and why?”
7. In the same conversation ask the follow-up: “What does clause 12 let us do?”
   Expect the audit/recovery right and its 24-month window.

Repeat the main overbilling question five times before a customer demo; every run must
return USD 264,300.

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `mcp.server.fastmcp` import fails or APIs differ | MCP 2.x is installed. Run `make install`; this project pins `mcp==1.30.0` (`mcp<2`). |
| `asyncio.run() cannot be called from a running event loop` | A Workbench entry script started a server in the Jupyter kernel. Use only `mcp_server/start_mcp.py` or `app/start_app.py`; they launch a child process. |
| MCP request returns 302 to a login page | Workbench sign-in is still enabled for `iceberg-mcp`. Turn unauthenticated access on and restart it. |
| MCP request returns 401 | Without a header this is expected. If Studio gets 401, fix the connector credential to `Authorization: Bearer <MCP_API_KEY>` and ensure both values match. |
| Connector says not connected or has no tools | Check `MCP_PUBLIC_URL` includes `/mcp`, `/healthz` is 200, an unauthenticated `/mcp` request is 401 rather than 302, and refresh connector tools. |
| Mistral rejects connector operations | Regenerate or update `MISTRAL_API_KEY` with **Private and shared connectors** scope. |
| Impala returns 401 | Use the workload user name (often `HADOOP_USER_NAME`), not an email or home-folder alias, and its workload password. |
| Impala returns 503 or a connection closes | The Virtual Warehouse is suspended or starting. Wake it with a cheap Hue query and increase auto-suspend for demos. |
| `hdfs: command not found` | Add the matching Spark add-on to `contract-intel` (and to any interactive session running data lake checks). The seed job and MCP app do not need it. |
| Data lake upload says permission denied | Grant the Application owner's workload identity write access to `CONTRACTS_RAW_PATH` in Ranger/IDBroker. |
| Hue runs only one statement | Select **all text** in the SQL file before Run. |
