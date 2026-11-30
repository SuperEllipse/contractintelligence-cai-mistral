-- Expected: 3
SELECT COUNT(*) AS vendor_count FROM contracts_demo.vendors;

-- Expected: 340 invoice lines
SELECT COUNT(*) AS invoice_line_count FROM contracts_demo.vendor_invoices;

-- Expected: 24 distinct invoices for each of V001, V002 and V003
SELECT vendor_id, COUNT(DISTINCT invoice_id) AS invoice_count
FROM contracts_demo.vendor_invoices GROUP BY vendor_id ORDER BY vendor_id;

-- Before contract load expected: contracts=0, rates=0, clauses=0.
-- After sample_contract_meridian.sql expected: contracts=1, rates=9, clauses=7.
SELECT 'contracts' AS object_name, COUNT(*) AS row_count FROM contracts_demo.contracts
UNION ALL
SELECT 'contract_rate_schedule', COUNT(*) FROM contracts_demo.contract_rate_schedule
UNION ALL
SELECT 'contract_clauses', COUNT(*) FROM contracts_demo.contract_clauses;

-- Before contract load expected: NO_CONTRACT_ON_FILE, 340
-- After Meridian sample load: ABOVE_CONTRACT_RATE=5, NOT_IN_RATE_SCHEDULE=3,
-- OK=92, NO_CONTRACT_ON_FILE=240.
SELECT variance_status, COUNT(*) AS line_count
FROM contracts_demo.v_invoice_rate_variance
GROUP BY variance_status ORDER BY variance_status;

-- After Meridian sample load expected: 264300.00
SELECT SUM(variance_amount) AS meridian_overbilling
FROM contracts_demo.v_invoice_rate_variance
WHERE contract_ref = 'MDS-MSA-2024-017' AND variance_amount > 0;

-- After Meridian sample load expected:
-- ABOVE_CONTRACT_RATE / DR-OPS = 151200.00
-- ABOVE_CONTRACT_RATE / DR-STBY = 75600.00
-- NOT_IN_RATE_SCHEDULE / FUEL-SUR = 37500.00
SELECT variance_status, service_code, SUM(variance_amount) AS overbilling
FROM contracts_demo.v_invoice_rate_variance
WHERE contract_ref = 'MDS-MSA-2024-017' AND variance_amount > 0
GROUP BY variance_status, service_code
ORDER BY variance_status, service_code;
