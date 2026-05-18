.PHONY: install test lint demo blotter clean

install:
	@if command -v uv >/dev/null 2>&1; then uv sync --extra dev; else python3 -m pip install -e ".[dev]"; fi

test:
	@if command -v uv >/dev/null 2>&1; then uv run pytest; else python3 -m pytest; fi

lint:
	@if command -v uv >/dev/null 2>&1; then uv run ruff check src tests; else python3 -m ruff check src tests; fi
	@if command -v uv >/dev/null 2>&1; then uv run mypy src/miniedge; else python3 -m mypy src/miniedge; fi

demo:
	@if command -v uv >/dev/null 2>&1; then uv run python scripts/run_all.py --scenario calm_market --seed 7 --minutes 5 --speed 120; else python3 scripts/run_all.py --scenario calm_market --seed 7 --minutes 5 --speed 120; fi

blotter:
	@if command -v uv >/dev/null 2>&1; then uv run streamlit run ui/blotter_app.py; else python3 -m streamlit run ui/blotter_app.py; fi

clean:
	rm -rf .pytest_cache .ruff_cache .mypy_cache htmlcov .coverage dist build *.egg-info
