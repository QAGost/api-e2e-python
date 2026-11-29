# api-e2e-python

Acceptance tests for the [Toolshop REST API](https://api.practicesoftwaretesting.com/api/documentation), at the service layer:

- **Black-box:** tests use only the public HTTP API. Every precondition (customer, cart, order) is set up through the API, never through a database or a back door.
- **Requirements-driven:** the tests come from acceptance criteria in [specs/acceptance_criteria.yaml](specs/acceptance_criteria.yaml), which are derived from the published OpenAPI description. A pinned copy of that description is in [specs/openapi.json](specs/openapi.json).
- **Run against a deployed system:** by default the public deployment. Set `--base-url` or `TOOLSHOP_BASE_URL` to target another environment.
- **Traceable:** each test declares the criteria it verifies. Each run produces a matrix from requirement to criterion to tests to outcome.

## Running

```sh
python -m venv .venv
.venv/Scripts/activate        # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

pytest                                        # full suite against the public deployment (~4 min)
pytest --base-url http://localhost:8091       # against another environment
pytest --collect-only -q                      # check traceability without calling the API
pytest -k cart                                # a subset (criteria outside it show as "not run")
```

Each run writes these files to `reports/`:

| File | For |
|---|---|
| `traceability.md` | People: summary per requirement, then each criterion with its status and tests |
| `traceability.json` | Tools: the same data, machine-readable |
| `junit.xml` | CI: each test case carries a `verifies` property listing its criterion ids |

On GitHub Actions the Markdown matrix is also added to the job summary.

## How traceability works

```python
@pytest.mark.verifies("CART-01.AC4")
def test_updating_quantity_is_applied_and_idempotent(api, cart, products): ...
```

The plugin in [traceability/](traceability/pytest_plugin.py) enforces the links at collection time, before any request is sent:

- a test under `acceptance/` without a `verifies` marker is an error;
- a marker that names an id missing from the criteria file is an error;
- with `trace_strict = true` (set in `pyproject.toml`), a criterion with no test fails the run.

It then rolls test outcomes up to each criterion:

| Status | Meaning |
|---|---|
| passing | all its tests passed |
| failing | at least one of its tests failed or errored |
| known defect | a test is a strict `xfail` that records a confirmed defect; it fails the run once the defect is fixed, so the marker gets removed |
| not run | its tests were deselected (`-k` / `-m`) |
| uncovered | no test verifies it |

If you select only some files (`pytest acceptance/test_cart.py`), the plugin skips the coverage check and doesn't write the matrix. Otherwise every criterion outside that selection would wrongly show as uncovered.

## What the tests check

For each criterion the tests check four things:

- **The response contract:** the status code, a JSON content type, and the body against the schema in the pinned OpenAPI description ([contract.py](acceptance/support/contract.py)).
- **Data and side effects:** a follow-up call confirms the change actually happened. A registered account can log in, a cart line can be read back, a deleted cart returns 404, and a placed order appears in the customer's list but not in another customer's.
- **Behaviour rules:** idempotency of PUT and DELETE, 401 for missing or bad tokens, 403 for admin-only resources, 422 validation, 404 for unknown ids, 405 for unsupported methods, and 409 for duplicates.
- **Edge cases and non-functional behaviour:** pagination across all pages and past the last one, filtering, and special characters in search and in names. Also oversized fields and empty or malformed bodies. Response times are covered by the k6 load tests; see [Performance criteria](#performance-criteria-k6).

Some things are deliberately not tested:

- **`Location` header on 201:** the API doesn't promise it, so asserting it would test a promise that was never made.
- **Rate limiting (429):** triggering it means flooding a shared public system.
- **Admin write operations (brands, categories, products):** these would change the shared catalogue that other users depend on.

## Performance criteria (k6)

Response times are requirement `PERF-01` in the same criteria file, but pytest doesn't verify them. Timing a single request proves little and flakes on shared infrastructure. The k6 tests in [k6-toolshop-load](https://github.com/QAGost/k6-toolshop-load) verify them instead:

- **Thresholds carry criterion ids:** each k6 threshold names the criterion it verifies, and every k6 run writes an evidence file, `smoke.criteria.json`, with the outcome and measured value per criterion.
- **The matrix reads evidence files:** the traceability plugin reads any such file in `reports/external/`, or wherever `--external-results` points. A criterion with no evidence shows as "not run", not "uncovered".
- **CI fetches the latest evidence:** the acceptance workflow downloads the latest successful k6 smoke result before running.

To add your own evidence locally:

```sh
k6 run ../k6-toolshop-load/scripts/smoke.js      # in the k6 repo; writes smoke.criteria.json
pytest --external-results=../k6-toolshop-load/smoke.criteria.json   # keep the '=': see below
```

Write the option with `=`. pytest chooses its root directory from any argument that looks like a path, and that includes an option's value given as a separate word. A separate `../...` would move the root up a folder, and the run would lose its configuration.

## Measuring test quality: response mutation testing

A passing suite only shows that the tests *ran*. It doesn't show they would *catch* a bug. [mutation/](mutation/) measures that, without touching the system's code:

1. A local proxy ([proxy.py](mutation/proxy.py)) sits between the tests and the API. The tests don't change; they just get `--base-url` pointed at the proxy.
2. **Baseline:** the whole suite runs through the proxy unmutated. It must pass, which proves the proxy is transparent. It also records which test triggers which response: each request carries an `X-Acceptance-Test` header naming the test.
3. **Mutants:** each one in [mutants.py](mutation/mutants.py) is a realistic fault aimed at one criterion. Examples: a total off by one cent, a sort ignored, a second identical DELETE answering 404, a 403 turned into 200, a 4-second response.
4. For each mutant, only the tests that hit its operation run, and the run stops at the first failure.
   - **Killed:** a test failed, so the suite catches that fault.
   - **Survived:** every test passed although the response was corrupted. That's a weak or missing assertion to fix.
   - **Not exercised:** no test triggered a response the mutant could change.

```sh
python -m mutation --list                 # the catalogue
python -m mutation                        # all mutants (baseline ~4 min, then ~20 s per mutant)
python -m mutation --criterion CART-01    # just one requirement's mutants
```

Results go to `reports/mutation.md` and `.json`. The next suite run adds a mutation column to the traceability matrix. A survivor makes the command exit with code 1.

Things to know:

- A kill caused by a **setup error** rather than an assertion is weaker evidence. For example, a fixture's helper fails before the test's own check runs. The report marks which kind each kill was.
- Known-defect (`xfail`) tests are left out of mutant runs, because they're expected to fail and can't kill anything.
- **Independent mutants:** mutants are only independent evidence when someone who hasn't seen the tests writes them. [AUTHORING_PROMPT.md](mutation/AUTHORING_PROMPT.md) is a prompt for a different model that gets the criteria and the spec but not the tests. Its output goes in `mutation/mutants_external.py`, which is loaded automatically.
- **Adding a mutant:** pick a criterion, think of a bug a developer could plausibly ship that it should catch, and write it as a response change. A criterion with no mutants shows as `—` in the matrix.
- Because the proxy only changes responses, it can't simulate faults that need the server's state to change, such as a PUT that isn't idempotent on the server.

## Writing a test

1. Add or find the criterion in `specs/acceptance_criteria.yaml`. Write it as observable behaviour (given / when / then), and give it an id prefixed with its requirement id.
2. Write the test in the matching `acceptance/test_*.py` file. Arrange the starting state with helpers from [toolshop.py](acceptance/support/toolshop.py), make exactly the call under test, then assert with `expect()` or `conforms()`, plus a follow-up call when the criterion is about a side effect.
3. Tag it `@pytest.mark.verifies("<criterion id>")`.

Each test creates its own customer and cart, with unique `@example.com` addresses, so tests don't depend on each other or on existing data. When a test fails, its report includes the HTTP requests and responses it made.

## Security and code quality

See [SECURITY.md](SECURITY.md) for the reporting policy and the full list of controls. In short:

- **Pinned dependencies:** `requirements.txt` pins direct dependencies, and `requirements-lock.txt` pins the full environment. Dependabot proposes updates weekly, with a 7-day cooldown.
- **Pre-commit hook:** enable it once per clone with `git config core.hooksPath .githooks`. Before each commit it runs:
  - the offline secret scan,
  - ruff lint and format checks,
  - the offline tests,
  - the traceability gate.
- **CI ([ci.yml](.github/workflows/ci.yml)):** the deterministic merge gate. It runs the same checks plus `pip-audit`.
- **Acceptance and mutation workflows:** these depend on the third-party demo API, so they are deliberately not required checks.
- **Workflow hardening:** every action is pinned to a commit SHA, tokens are read-only, and inputs reach scripts only through validated environment variables.

## Findings against the deployed system (2026-11-29)

Each finding below is recorded as a strict `xfail` on its criterion, except the first, which is handled in a criterion note:

| Criterion | Finding |
|---|---|
| ORD-01 (note) | `POST /invoices` returns **201**; the spec documents **200**. The test accepts 201. |
| AUTH-01.AC7 | Registration accepts `not-an-email` as an email address, although the spec declares `format: email`. |
| PAY-01.AC3 | `/payment/check` accepts a `payment_method` outside the spec's enum. |
| API-01.AC2 | Invoices return `null` for `additional_discount_percentage`, `status_message` and the line discount fields, which the spec declares as non-nullable. |
| API-01.AC4 | 405 responses have no `Allow` header, which RFC 9110 requires. |

Two things were also observed with no matching requirement:

- A product with `in_stock: false` can still be added to a cart.
- The spec documents only 401 for `GET /users`, but a customer token gets 403.

Before turning either into a criterion, confirm the intended behaviour with the product owner.
