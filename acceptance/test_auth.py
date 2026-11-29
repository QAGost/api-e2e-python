"""AUTH-01 registration, AUTH-02 login and session, AUTH-03 authorization."""

import pytest

from acceptance.support import toolshop
from acceptance.support.contract import conforms, expect

verifies = pytest.mark.verifies


# --- AUTH-01 Customer registration -------------------------------------------


@verifies("AUTH-01.AC1", "API-01.AC2")
def test_registering_with_valid_details_creates_the_account(api):
    details = toolshop.customer_details()

    body = conforms(api.post("/users/register", json=details), "POST /users/register", 201)

    assert body["id"]
    assert {k: body[k] for k in ("first_name", "last_name", "email")} == {
        k: details[k] for k in ("first_name", "last_name", "email")
    }
    assert "password" not in body
    # Side effect: the account really exists - the new credentials work.
    token = toolshop.login(api, details["email"], details["password"])
    assert expect(api.get("/users/me", token=token), 200)["id"] == body["id"]


@verifies("AUTH-01.AC2")
def test_registering_an_existing_email_is_refused(api, customer):
    again = toolshop.customer_details(email=customer.email)

    body = expect(api.post("/users/register", json=again), 409)

    assert "email" in body


@verifies("AUTH-01.AC3")
@pytest.mark.parametrize(
    "password, broken_rule",
    [
        ("Sh0rt!", "at least 8 characters"),
        ("alllowercase1!", "uppercase"),
        ("NoDigitsHere!", "number"),
        ("NoSymbols123", "symbol"),
    ],
)
def test_registering_with_a_weak_password_is_refused(api, password, broken_rule):
    body = expect(api.post("/users/register", json=toolshop.customer_details(password=password)), 422)

    assert "password" in body
    assert any(broken_rule in message for message in body["password"]), body["password"]


@verifies("AUTH-01.AC4")
@pytest.mark.parametrize("missing", ["first_name", "last_name", "email", "password"])
def test_registering_without_a_required_field_is_refused(api, missing):
    details = toolshop.customer_details()
    del details[missing]

    body = expect(api.post("/users/register", json=details), 422)

    assert set(body) == {missing}


@verifies("AUTH-01.AC4")
@pytest.mark.parametrize("raw_body", ["", "{not json"], ids=["empty", "malformed"])
def test_registering_with_an_unusable_body_is_refused(api, raw_body):
    response = api.post("/users/register", data=raw_body, headers={"Content-Type": "application/json"})

    body = expect(response, 422)

    assert {"first_name", "last_name", "email", "password"} <= set(body)


@verifies("AUTH-01.AC5")
@pytest.mark.parametrize("field, limit", [("first_name", 40), ("last_name", 20)])
def test_registering_with_an_oversized_field_is_refused(api, field, limit):
    at_limit = api.post("/users/register", json=toolshop.customer_details(**{field: "x" * limit}))
    expect(at_limit, 201)

    over = expect(api.post("/users/register", json=toolshop.customer_details(**{field: "x" * (limit + 1)})), 422)

    assert set(over) == {field}


@verifies("AUTH-01.AC6")
def test_names_with_special_characters_survive_a_round_trip(api):
    customer = toolshop.new_customer(api, first_name="Zoë-Ånne", last_name="O'Brien 测试")

    me = expect(api.get("/users/me", token=customer.token), 200)

    assert (me["first_name"], me["last_name"]) == ("Zoë-Ånne", "O'Brien 测试")


@verifies("AUTH-01.AC7")
@pytest.mark.xfail(
    strict=True,
    reason="DEFECT: the deployed API registers 'not-an-email' as an email address "
    "(observed 2026-11-29); spec declares format: email",
)
def test_registering_with_an_invalid_email_is_refused(api):
    body = expect(api.post("/users/register", json=toolshop.customer_details(email="not-an-email")), 422)

    assert "email" in body


# --- AUTH-02 Login and session ----------------------------------------------


@verifies("AUTH-02.AC1")
def test_login_with_correct_credentials_issues_a_bearer_token(api):
    details = toolshop.register(api)

    body = conforms(
        api.post("/users/login", json={"email": details["email"], "password": details["password"]}),
        "POST /users/login",
        200,
    )

    assert body["access_token"]
    assert body["token_type"].lower() == "bearer"
    assert body["expires_in"] > 0


@verifies("AUTH-02.AC2")
def test_login_with_a_wrong_password_is_refused(api, customer):
    response = api.post("/users/login", json={"email": customer.email, "password": customer.password + "x"})

    body = expect(response, 401)

    assert "access_token" not in body


@verifies("AUTH-02.AC3", "API-01.AC2")
def test_token_gives_access_to_own_profile_only(api, customer, other_customer):
    me = conforms(api.get("/users/me", token=customer.token), "GET /users/me", 200)

    assert me["id"] == customer.id
    assert me["email"] == customer.email
    assert me["id"] != other_customer.id


@verifies("AUTH-02.AC4")
def test_profile_without_token_is_refused(api):
    assert expect(api.get("/users/me"), 401)["message"] == "Unauthorized"


@verifies("AUTH-02.AC5")
def test_token_is_rejected_after_logout(api, customer):
    expect(api.get("/users/logout", token=customer.token), 200)

    expect(api.get("/users/me", token=customer.token), 401)


@verifies("AUTH-02.AC6")
@pytest.mark.parametrize(
    "token",
    [
        "garbage",
        # Well-formed JWT shape, signed with a key the server does not hold.
        "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJhZG1pbiJ9.c2lnbmF0dXJlLW5vdC12YWxpZA",  # secret-scan: allow (forged on purpose, no valid signature)
    ],
    ids=["malformed", "forged"],
)
def test_invalid_token_is_refused(api, token):
    expect(api.get("/users/me", token=token), 401)


# --- AUTH-03 Authorization ---------------------------------------------------


@verifies("AUTH-03.AC1")
def test_customer_cannot_list_all_users(api, customer):
    body = expect(api.get("/users", token=customer.token), 403)

    assert "data" not in body


@verifies("AUTH-03.AC2")
@pytest.mark.parametrize("report", ["customers-by-country", "total-sales-per-country"])
def test_customer_cannot_read_sales_reports(api, customer, report):
    expect(api.get(f"/reports/{report}", token=customer.token), 403)
