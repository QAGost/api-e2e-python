# Security Policy

## Scope

This is a **portfolio and demo project**: an acceptance test suite, its traceability and mutation
tooling, and the CI around them. The tests run against the public Toolshop demo API
(practicesoftwaretesting.com) with throwaway users they register themselves, on reserved
`@example.com` addresses. No credentials are needed or stored.

Reports are welcome, especially about:

- a committed credential or token, in the files or the git history;
- a workflow that runs untrusted input or code with write permissions;
- a vulnerable or compromised dependency in `requirements-lock.txt` or a pinned action;
- a test, the mutation proxy or a helper that sends data somewhere it should not go.

The system under test belongs to its owners (Testsmith). A vulnerability in the Toolshop API is
reported to them, not here. Its observed defects are recorded in this repository's README only as
test findings.

## Supported versions

Only the `main` branch is maintained.

## Reporting a vulnerability

Please **do not open a public issue with details**. Use GitHub's private reporting instead:
**Security** tab, then **Report a vulnerability**. You can expect an initial reply within 7 days.

## What is in place

| Control | Where |
|---------|-------|
| No credentials anywhere: tests create their own throwaway users; `.env` files are gitignored | `acceptance/support/toolshop.py`, `.gitignore` |
| Secret scan of staged files before every commit, and of all tracked files in CI | `.githooks/pre-commit`, `devtools/check_secrets.py`, `ci.yml` |
| Lint, offline tests and the traceability gate on every push to `main` and every pull request | `.github/workflows/ci.yml` |
| Pinned dependencies plus a full lock file; vulnerability audit (`pip-audit`) on every push, pull request and weekly | `requirements*.txt`, `ci.yml` |
| GitHub Actions pinned to full commit SHAs, read-only tokens, no persisted checkout credentials | `.github/workflows/` |
| Workflow inputs passed through environment variables and validated, never interpolated into scripts | `acceptance.yml`, `mutation.yml` |
| Automated update PRs for dependencies and actions, with a 7-day cooldown | `.github/dependabot.yml` |
| The mutation proxy listens on `127.0.0.1` only, and its reports redact tokens and passwords | `mutation/proxy.py`, `mutation/__main__.py` |
| Failure reports show only the first characters of a bearer token | `acceptance/support/client.py` |
| Commits are signed (SSH signing key) and show as Verified on GitHub | git history |
| `main` is protected: changes only via pull request with passing CI, signed commits; no force pushes or deletion | GitHub ruleset |
| Static security analysis of the Python code and workflows (CodeQL) | GitHub code scanning |
