-- Remove the complete demo schema.
DROP VIEW IF EXISTS contracts_demo.v_invoice_rate_variance;
DROP TABLE IF EXISTS contracts_demo.contract_clauses;
DROP TABLE IF EXISTS contracts_demo.contract_rate_schedule;
DROP TABLE IF EXISTS contracts_demo.contracts;
DROP TABLE IF EXISTS contracts_demo.vendor_invoices;
DROP TABLE IF EXISTS contracts_demo.vendors;
DROP DATABASE IF EXISTS contracts_demo;
