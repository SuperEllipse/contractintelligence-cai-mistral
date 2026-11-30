# Contract Intelligence: Cloudera + Mistral

A demo for checking vendor invoices in governed Cloudera Iceberg tables against
contract terms extracted and reasoned over by Mistral.

## Runbook

The completed project will satisfy these checks:

1. Install dependencies with `make install`, then run offline tests with `make test`.
2. Run `make check` in a configured Cloudera AI Workbench session.
3. Run the `seed-data` job and verify that the variance view initially contains only
   `NO_CONTRACT_ON_FILE`; three generated contract PDFs should exist.
4. Deploy the MCP application with unauthenticated Workbench access. Verify that an
   unauthenticated request returns 401 and an authenticated MCP client lists two tools.
5. Register the Studio connector and run `make agent`; the command prints an agent ID.
6. Open the web application, upload and confirm the Meridian contract, and ask the
   overbilling question. The expected total is USD 264,300, split into USD 151,200,
   USD 75,600, and USD 37,500 with clauses 7.3, 8.4, and 8.2. Repeat five times and
   verify that the control vendors show no overbilling.

Implementation and deployment details are added in subsequent build steps.
## TALK TO DATA 