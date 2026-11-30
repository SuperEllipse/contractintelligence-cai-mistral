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
## TALK TO DATA 