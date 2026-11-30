-- Demo reset: preserve vendors and invoices.
DELETE FROM contracts_demo.contract_clauses WHERE contract_ref IS NOT NULL;
DELETE FROM contracts_demo.contract_rate_schedule WHERE contract_ref IS NOT NULL;
DELETE FROM contracts_demo.contracts WHERE contract_ref IS NOT NULL;
