.PHONY: install test lint demo scenario report pricing-demo amm-demo rfq-demo risk-demo blotter clean

install:
	@if command -v uv >/dev/null 2>&1; then uv sync --extra dev; else python3 -m pip install -e ".[dev]"; fi

test:
	@if command -v uv >/dev/null 2>&1; then uv run pytest; else python3 -m pytest; fi

lint:
	@if command -v uv >/dev/null 2>&1; then uv run ruff check src tests scripts ui; else python3 -m ruff check src tests scripts ui; fi
	@if command -v uv >/dev/null 2>&1; then uv run mypy src/miniedge; else python3 -m mypy src/miniedge; fi

demo:
	@if command -v uv >/dev/null 2>&1; then PYTHONPATH=src uv run python scripts/run_all.py --scenario calm_market --seed 7 --minutes 5 --speed 500; else PYTHONPATH=src python3 scripts/run_all.py --scenario calm_market --seed 7 --minutes 5 --speed 500; fi

scenario:
	@if command -v uv >/dev/null 2>&1; then PYTHONPATH=src uv run python scripts/run_all.py --scenario $${SCENARIO:-calm_market} --seed $${SEED:-7} --minutes $${MINUTES:-5} --speed $${SPEED:-500}; else PYTHONPATH=src python3 scripts/run_all.py --scenario $${SCENARIO:-calm_market} --seed $${SEED:-7} --minutes $${MINUTES:-5} --speed $${SPEED:-500}; fi

report:
	@if command -v uv >/dev/null 2>&1; then PYTHONPATH=src uv run python scripts/make_report.py; else PYTHONPATH=src python3 scripts/make_report.py; fi

pricing-demo:
	@if command -v uv >/dev/null 2>&1; then PYTHONPATH=src uv run python scripts/run_pricing_demo.py --seed 7 --steps 8 --speed 500; else PYTHONPATH=src python3 scripts/run_pricing_demo.py --seed 7 --steps 8 --speed 500; fi

amm-demo:
	@if command -v uv >/dev/null 2>&1; then PYTHONPATH=src uv run python scripts/run_amm_demo.py --seed 7 --steps 20 --speed 500; else PYTHONPATH=src python3 scripts/run_amm_demo.py --seed 7 --steps 20 --speed 500; fi

rfq-demo:
	@if command -v uv >/dev/null 2>&1; then PYTHONPATH=src uv run python scripts/run_rfq_booking_demo.py --seed 7; else PYTHONPATH=src python3 scripts/run_rfq_booking_demo.py --seed 7; fi

risk-demo:
	@if command -v uv >/dev/null 2>&1; then PYTHONPATH=src uv run python scripts/run_risk_demo.py --seed 7 --steps 24 --speed 500; else PYTHONPATH=src python3 scripts/run_risk_demo.py --seed 7 --steps 24 --speed 500; fi

blotter:
	@if command -v uv >/dev/null 2>&1; then PYTHONPATH=src uv run streamlit run ui/blotter_app.py; else PYTHONPATH=src python3 -m streamlit run ui/blotter_app.py; fi

clean:
	rm -rf .pytest_cache .ruff_cache .mypy_cache htmlcov .coverage dist build *.egg-info
