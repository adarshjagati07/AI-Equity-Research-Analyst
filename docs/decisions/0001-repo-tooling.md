# 0001: Repo tooling

- **Status:** accepted
- **Date:** 2026-12-21

## Context

One developer, one laptop and a public repo. A fresh clone should run with a few commands, CI should match the laptop, and a leaked API key must be hard to commit by accident. Everything must be free.

## Options

| Need | Considered | Chosen |
|---|---|---|
| Python version and packages | pip + venv, Poetry, uv | uv |
| Lint and format | Black + isort + Flake8, Ruff | Ruff |
| Checks before commit | CI only, plain git hooks, pre-commit | pre-commit with gitleaks and Ruff |
| Local services | installed on the Mac, Docker Compose | Docker Compose |

## Choice and reasons

- **uv** installs Python 3.12 and the packages, and locks exact versions in `uv.lock`. CI runs `uv sync --locked`, which fails if the lock file is out of date.
- **Ruff** replaces three tools with one config. Hooks and CI call it through `uv run`, so its version is set in one place.
- **pre-commit with gitleaks** stops a secret before it enters git history. CI alone would catch it only after the push, when the key must already be treated as leaked.
- **Docker Compose** gives the same Postgres and pgvector versions on any machine. Ports bind to `127.0.0.1`. Credentials come from `.env`, and Compose stops with an error if one is missing.

## Related choices

- **MinIO image.** The MinIO project no longer publishes container images, so we use Chainguard's build, pinned by digest. The application will use only the S3 API, so the server can be replaced without code changes.
- **Tracing is not in the main Compose file.** Langfuse v4 also needs ClickHouse and Redis. Compose checks every variable in a file even when a profile is off, so a profile would force everyone to set Langfuse secrets. It will arrive with the tracing work in a separate `docker-compose.tracing.yml`.
- **GitHub Actions are pinned to commit SHAs**, because a tag can be moved to different code.

## Trade-offs

- Pinned digests and SHAs get no automatic security updates; they must be raised by hand.
- Hooks can be skipped with `--no-verify`. CI repeats the Ruff checks but not the gitleaks scan, so GitHub push protection should be turned on as a second layer.

## What would change our mind

- The pinned MinIO image becomes unavailable: switch to another S3-compatible server.
- The BM25 decision needs an extension such as `pg_search`: change the Postgres image.
- More contributors join: add gitleaks to CI and automate dependency updates.
