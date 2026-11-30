# Contract Intelligence: Cloudera + Mistral

A demo for checking vendor invoices in governed Cloudera Iceberg tables against
contract terms extracted and reasoned over by Mistral.

## Runbook

Start the Workbench session with the Spark add-on so the Hadoop client is available.
Copy `.env.example` to `/home/cdsw/.env`, fill in the service credentials, and set
`CONTRACTS_RAW_PATH` to a Ranger-writable data lake folder ending in `/`, for example:

```text
CONTRACTS_RAW_PATH=s3a://go01-demo/contracts-demo/raw/
```

Data lake access uses the Workbench workload identity through IDBroker and Ranger; no
AWS or S3 gateway keys are required. Then:

1. Install dependencies with `make install`, then run offline tests with `make test`.
2. Run `make check` in the configured session. The data lake check creates the folder,
   uploads and lists a temporary file, then removes it. If `hdfs` is unavailable, restart
   with the Spark add-on; if access is denied, grant the workload user access to the path
   through Ranger/IDBroker.
3. Run the `seed-data` job and verify that the variance view initially contains only
   `NO_CONTRACT_ON_FILE`; three generated contract PDFs should exist.
4. Deploy the MCP application with unauthenticated Workbench access. Verify that an
   unauthenticated request returns 401 and an authenticated MCP client lists two tools.
5. Register the Studio connector and run `make agent`; the command prints an agent ID.
6. Open the web application, upload and confirm the Meridian contract, and ask the
   overbilling question. The expected total is USD 264,300, split into USD 151,200,
   USD 75,600, and USD 37,500 with clauses 7.3, 8.4, and 8.2. Repeat five times and
   verify that the control vendors show no overbilling.

See `docs/DESIGN.md` for implementation and deployment details.

## Manual setup with SQL only

The committed files under `sql/` can be run in Hue or impala-shell without the Python
seed loader. In Hue, select **ALL text** before clicking Run, otherwise only the statement
under the cursor runs.

Run `sql/ddl.sql`, then `sql/seed_data.sql`. To test the agent without upload/OCR, run
`sql/sample_contract_meridian.sql`; it safely replaces existing Meridian contract rows.
Use `sql/checks.sql` for inspection, `sql/clear_contracts.sql` to restore the
no-contract-on-file demo state, and `sql/drop_all.sql` to remove the schema.

From a configured Workbench session, execute any complete file as the writer user with:

```bash
make sql FILE=sql/sample_contract_meridian.sql
```

Run the live, self-cleaning SQL-path verification with:

```bash
make verify-sql
```

The verifier clears contract data, loads and checks the Meridian sample and planted
USD 264,300 answer, checks the control vendors, and clears contract data again even when
a check fails.

## MCP server

The MCP Application requires `IMPALA_HOST`, `IMPALA_PORT`, `IMPALA_HTTP_PATH`,
`IMPALA_DATABASE`, `IMPALA_READER_USER`, `IMPALA_READER_PASSWORD`, `MCP_API_KEY`,
and optionally `MCP_MAX_ROWS` (default 500). `MCP_API_KEY` must contain at least 32
characters.

Run it locally from the repository root:

```bash
CDSW_APP_PORT=8100 python mcp_server/server.py
```

The health endpoint is public, while `/mcp` requires the connector key:

```bash
curl -i http://127.0.0.1:8100/healthz
curl -i http://127.0.0.1:8100/mcp
curl -i http://127.0.0.1:8100/mcp \
  -H "Authorization: Bearer $MCP_API_KEY" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  --data '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"1.0"}}}'
```

Deploy `mcp_server/start_mcp.py` as the `iceberg-mcp` Cloudera AI Application.
Unauthenticated Application access must be enabled so Mistral can reach the endpoint;
the server's bearer-key middleware provides application-level authentication. Register
the public `/mcp` URL in Mistral Studio with the header
`Authorization: Bearer <MCP_API_KEY>`. The connector should expose `get_schema` and
`execute_query`.

## TALK TO DATA