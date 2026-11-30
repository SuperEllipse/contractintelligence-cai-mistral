.PHONY: install test check seed seed-reset agent smoke vendor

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

agent:
	python agent/setup_agent.py

smoke:
	python agent/smoke_test.py

vendor:
	bash scripts/vendor_frontend.sh
