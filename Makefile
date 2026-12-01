.PHONY: install test check seed seed-reset demo-reset preflight sql verify-sql agent smoke vendor

install:
	python -m pip install -r requirements.txt

test:
	python -m pytest -q

check:
	python scripts/check_connectivity.py

seed:
	python seed/main.py

seed-reset:
	python seed/main.py --reset

demo-reset:
	python scripts/demo_reset.py

preflight:
	@python scripts/preflight.py

sql:
	@test -n "$(FILE)" || (echo "Usage: make sql FILE=sql/xyz.sql" >&2; exit 2)
	python scripts/run_sql_file.py "$(FILE)"

verify-sql:
	python scripts/verify_sql_path.py

agent:
	python agent/setup_agent.py

smoke:
	python agent/smoke_test.py

vendor:
	bash scripts/vendor_frontend.sh
