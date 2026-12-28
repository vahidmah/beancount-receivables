# Contributing

The rules for changes, for people and AI agents alike, are in [AGENTS.md](AGENTS.md). How the package is built is in [docs/architecture.md](docs/architecture.md), and the decisions behind it are in [docs/adr/](docs/adr/).

## Setup

Requires [uv](https://docs.astral.sh/uv/) and [pre-commit](https://pre-commit.com/). Tool settings are in [`pyproject.toml`](pyproject.toml).

```shell
uv sync --all-extras   # a plain `uv sync` removes Fava
pre-commit install     # commit and pre-push hooks
```

## Checks

```shell
uv run ruff format .
uv run ruff check .
uv run mypy src tests
uv run shellcheck scripts/*
uv run pytest        # fails below 100% branch coverage
```
