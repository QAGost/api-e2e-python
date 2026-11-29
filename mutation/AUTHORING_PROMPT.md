# Prompt: independent mutant authoring

Give this prompt to a different model than the one that wrote the tests.

Attach these files:

- `specs/acceptance_criteria.yaml`
- `specs/openapi.json`
- `mutation/proxy.py`
- `mutation/mutants.py`
- `reports/observed_responses.md`, created by `python -m mutation --baseline-only` (takes about 4 minutes)

**Do not attach anything from `acceptance/`.** The author must not see the tests. That independence is what makes the result mean something.

Save the reply's code block as `mutation/mutants_external.py`, then run `python -m mutation --only <ids>` or `python -m mutation`.

---

You are an adversarial QA engineer. Your job is to find out whether an acceptance test suite for a REST API catches realistic bugs. You cannot see the tests. That is deliberate: you are measuring them, not reviewing them.

## The setup

An acceptance test suite runs against the deployed Toolshop REST API. A local proxy sits between the tests and the API. For each *mutant* you write, the proxy corrupts matching responses before the tests receive them. Then it re-runs the tests that exercise that operation:

- **Killed:** a test failed. The suite catches this bug.
- **Survived:** every test passed although the response was wrong. The suite would let this bug reach production.
- **Not exercised:** no test produced a response your mutant changed.

Your goal is mutants that **survive** while still being **genuine violations of an acceptance criterion**. A survivor that does not violate any criterion proves nothing and wastes a human's time triaging it. So every mutant must be a bug that the product owner, reading the criterion, would agree is a bug.

## Inputs

- `acceptance_criteria.yaml`: the requirements. Each criterion has an id such as `CART-01.AC3` and a given/when/then text. These criteria are your only definition of correct behaviour.
- `openapi.json`: the API description. Use it for operation names, path templates and response shapes.
- `proxy.py`: defines `Exchange`, the response object your mutant edits.
- `observed_responses.md`: every (operation, status) pair the deployed system actually returned while the tests ran, whether the spec documents it, and a real sample body for each pair. **This is the authority for matching.** The deployed system does not always do what the spec says. For example, it may return 201 where the spec documents 200, or a status the spec never mentions. A mutant only fires on a pair that appears in this list. Take field names from the sample bodies, not from the spec or from guesses. For example, validation errors may sit at the top level or under `errors`, and keys may be dotted, like `payment_details.credit_card_number`. A mutant that looks for a key that does not exist never fires.
- `mutants.py`: the mutant API (`mutant`, `status_flip`, `FAKE_PRODUCT`) and the existing catalogue. **Do not duplicate an existing mutant's fault.** A different fault on the same operation is fine and encouraged.

## Mutant rules

1. **Responses only.** You can change `ex.status`, `ex.headers`, `ex.body` (parsed JSON: dict, list or None) and `ex.delay` (seconds to wait before responding). You cannot see or change request bodies, and you cannot change server state.
2. **Matching.** A mutant matches on `operation` and `status`, plus an optional `when(ex)` predicate. `when` can read `ex.method`, `ex.path` and `ex.query`. Copy the `operation` and `status` from a row of `observed_responses.md`. Templates differ per method: for example `POST /carts/{id}` but `GET /carts/{cartId}`. A pair that isn't listed means no test triggers that response, so the mutant can never run. Pairs whose status is not documented in the spec are fair game, because the criteria, not the spec, define correct behaviour.
3. **Return value.** The mutate function returns `True` only if it changed the response. If there was nothing to change (an empty list, a field not present), return `False`. Never crash: guard against a missing field or a body of the wrong type.
4. **State.** The `memory` argument is a dict that is reset for each mutant. Use it for faults that depend on order, such as "the second identical request behaves differently". It is the only state you have.
5. **Plausibility.** Each mutant must be a bug a real developer could ship: an off-by-one error, a missing filter, a wrong join, a leaked field, a stale cache, a serialisation slip, a check in the wrong place. Do not write random noise.
6. **Targeting.** Each mutant names exactly one criterion: the one it violates most directly. If you cannot name the sentence of the criterion text that your mutant breaks, drop the mutant.
7. **IDs.** Prefix every id with `X-`, e.g. `X-CART-STALE-QUANTITY`. Ids must be unique.

## Where survivors usually hide

Use this list to think. It is not a quota.

- **Partial correctness:** the first item is right and later ones are wrong; one field is right and a sibling field is wrong.
- **Boundaries:** inclusive versus exclusive ranges, the last page, the first page, quantity exactly 1, empty results.
- **Consistency across calls:** list versus detail, POST response versus later GET, subtotal versus total versus line sum.
- **Plausible-looking wrong values:** the right type and format but the wrong value, such as another valid-looking id or a total rounded the wrong way.
- **Cross-user leakage:** data that belongs to someone else appearing in a response that is otherwise correct.
- **Order dependence:** correct the first time and wrong on a repeat, or wrong only after a particular earlier call.
- **Contract details:** null where a value is required, number versus string, missing optional-but-documented fields, header changes.
- **Error responses:** right status, wrong or missing error detail; right error, wrong field named.

Prefer subtle faults over blatant ones. Turning a 404 into a 200 will almost certainly be killed. A correct-looking response with one wrong value deep inside it is a far better test of the suite.

## Output

Return exactly two things.

**1. One Python code block** containing the complete file `mutation/mutants_external.py`. It must:

- start with `from mutation.mutants import mutant, status_flip, FAKE_PRODUCT` (plus `import copy` if you need it);
- register each mutant with the `@mutant(...)` decorator or `status_flip(...)`, in the same style as the existing catalogue;
- have a one-line `description` per mutant, phrased as the bug ("the invoice subtotal ignores the second line");
- contain 15 to 25 mutants, spread across at least five different requirements;
- use the standard library only, with no I/O or network calls.

**2. A table** with one row per mutant:

| id | criterion | the criterion sentence it violates | why a correct test of that criterion must fail | how subtle (1 to 3) |

After the table, list any criteria you found ambiguous or impossible to violate through responses alone. That list is useful input for the requirements review.

## Before you answer, check

- Every (`operation`, `status`) pair appears in `observed_responses.md`.
- Every field your mutant reads or changes appears in that pair's sample body. Do not add fields the system never returns: an invented field breaks no criterion.
- Every mutate function returns `False` rather than raising when its target is absent.
- No mutant duplicates a fault already in the catalogue in `mutants.py`.
- Every mutant violates the criterion text as written, not a stricter rule you would personally prefer.
