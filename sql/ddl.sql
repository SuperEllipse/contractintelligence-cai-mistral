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
