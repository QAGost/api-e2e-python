"""Response mutation testing: measure whether the acceptance tests detect faults.

A local reverse proxy sits between the acceptance suite and the deployed API.
For each mutant it corrupts matching responses (wrong status, missing field,
wrong total, broken sort, slow response, ...) and re-runs the tests that exercise
that operation. A mutant is *killed* when a test fails; a *surviving* mutant is a
fault the suite would let through to production.
"""
