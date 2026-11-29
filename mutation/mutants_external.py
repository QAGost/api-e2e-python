from mutation.mutants import mutant, status_flip


@mutant(
    "X-REG-DUPLICATE-GENERAL-ERROR",
    "AUTH-01.AC2",
    "POST /users/register",
    409,
    "a duplicate email is rejected as a general error instead of on the email field",
)
def _(ex, m):
    if not isinstance(ex.body, dict):
        return False
    if "email" in ex.body:
        ex.body["message"] = ex.body.pop("email")
        return True
    errors = ex.body.get("errors")
    if isinstance(errors, dict) and "email" in errors:
        ex.body["message"] = errors.pop("email")
        return True
    return False


@mutant(
    "X-REG-WEAK-PASSWORD-WRONG-FIELD",
    "AUTH-01.AC3",
    "POST /users/register",
    422,
    "a weak password is reported against the email field",
)
def _(ex, m):
    if not isinstance(ex.body, dict):
        return False
    if "password" in ex.body:
        ex.body["email"] = ex.body.pop("password")
        return True
    errors = ex.body.get("errors")
    if isinstance(errors, dict) and "password" in errors:
        errors["email"] = errors.pop("password")
        return True
    return False


@mutant(
    "X-REG-LONG-NAME-GENERAL-ERROR",
    "AUTH-01.AC5",
    "POST /users/register",
    422,
    "a name longer than its maximum is rejected without naming the name field",
)
def _(ex, m):
    if not isinstance(ex.body, dict):
        return False
    for field in ("first_name", "last_name"):
        if field in ex.body:
            ex.body.pop(field)
            ex.body["message"] = "The given data was invalid."
            return True
    errors = ex.body.get("errors")
    if isinstance(errors, dict):
        for field in ("first_name", "last_name"):
            if field in errors:
                errors.pop(field)
                ex.body["message"] = "The given data was invalid."
                return True
    return False


@mutant(
    "X-ME-CHANGED-EMAIL",
    "AUTH-02.AC3",
    "GET /users/me",
    200,
    "the own profile is returned with another customer's email",
)
def _(ex, m):
    if not isinstance(ex.body, dict) or "email" not in ex.body:
        return False
    ex.body["email"] = "other-customer@example.com"
    return True


@mutant(
    "X-LOGIN-TOKEN-TYPE-WRONG",
    "AUTH-02.AC1",
    "POST /users/login",
    200,
    "login returns a positive expiry but declares a non-Bearer token type",
)
def _(ex, m):
    if not isinstance(ex.body, dict) or "expires_in" not in ex.body:
        return False
    ex.body["token_type"] = "Basic"
    return True


@mutant(
    "X-LIST-WRONG-LAST-PAGE", "CAT-01.AC1", "GET /products", 200, "the paging metadata claims the last page is zero"
)
def _(ex, m):
    if not isinstance(ex.body, dict) or "last_page" not in ex.body:
        return False
    ex.body["last_page"] = 0
    return True


@mutant(
    "X-LIST-INCLUSIVE-UPPER-LEAK",
    "CAT-01.AC3",
    "GET /products",
    200,
    "a price-filter response changes the upper-bound price without changing the product",
    when=lambda ex: "between" in ex.query,
)
def _(ex, m):
    data = ex.body.get("data") if isinstance(ex.body, dict) else None
    if not isinstance(data, list) or not data:
        return False
    product = data[-1]
    if not isinstance(product, dict) or "price" not in product:
        return False
    product["price"] = 1000000.0
    return True


@mutant(
    "X-CATEGORY-NAME-WRONG",
    "CAT-01.AC4",
    "GET /products",
    200,
    "a category filter changes the returned product's category name",
    when=lambda ex: "by_category" in ex.query,
)
def _(ex, m):
    data = ex.body.get("data") if isinstance(ex.body, dict) else None
    if not isinstance(data, list):
        return False
    for product in data:
        category = product.get("category") if isinstance(product, dict) else None
        if isinstance(category, dict) and "name" in category:
            category["name"] = "Not the requested category"
            return True
    return False


@mutant(
    "X-DETAIL-NAME-DRIFT",
    "CAT-01.AC5",
    "GET /products/{productId}",
    200,
    "the product detail name differs from the list entry",
)
def _(ex, m):
    if not isinstance(ex.body, dict) or "name" not in ex.body:
        return False
    ex.body["name"] = ex.body["name"] + " (stale detail)"
    return True


@mutant(
    "X-CART-WRONG-LINE-PRODUCT",
    "CART-01.AC2",
    "GET /carts/{cartId}",
    200,
    "an added product appears on the cart line as a different product",
)
def _(ex, m):
    lines = ex.body.get("cart_items") if isinstance(ex.body, dict) else None
    if not isinstance(lines, list) or not lines:
        return False
    line = lines[0]
    if not isinstance(line, dict) or "product" not in line:
        return False
    product = line["product"]
    if not isinstance(product, dict) or "id" not in product:
        return False
    product["id"] = "01MUTANTPRODUCT000000000000"
    return True


@mutant(
    "X-CART-ZERO-QUANTITY",
    "CART-01.AC4",
    "GET /carts/{cartId}",
    200,
    "an update to a positive quantity is returned with quantity zero",
)
def _(ex, m):
    lines = ex.body.get("cart_items") if isinstance(ex.body, dict) else None
    if not isinstance(lines, list) or not lines:
        return False
    line = lines[0]
    if not isinstance(line, dict) or "quantity" not in line:
        return False
    line["quantity"] = 0
    return True


status_flip(
    "X-CART-REMOVE-200",
    "CART-01.AC5",
    "DELETE /carts/{cartId}/product/{productId}",
    204,
    200,
    "removing a cart line answers 200 instead of 204",
)


@mutant(
    "X-PAY-VALID-MARKED-FALSE", "PAY-01.AC1", "POST /payment/check", 200, "a valid payment is returned as not valid"
)
def _(ex, m):
    if not isinstance(ex.body, dict):
        return False
    ex.body["valid"] = False
    return True


@mutant(
    "X-PAY-NUMBER-ERROR-REMOVED",
    "PAY-01.AC2",
    "POST /payment/check",
    422,
    "an invalid card number is refused without an error for that field",
)
def _(ex, m):
    errors = ex.body.get("errors") if isinstance(ex.body, dict) else None
    if not isinstance(errors, dict):
        return False
    for key in ("payment_details.card_number", "card_number", "number"):
        if key in errors:
            errors.pop(key)
            return True
    return False


@mutant(
    "X-PAY-UNSUPPORTED-WRONG-FIELD",
    "PAY-01.AC3",
    "POST /payment/check",
    422,
    "an unsupported payment method is rejected on a field other than payment_method",
)
def _(ex, m):
    if not isinstance(ex.body, dict):
        return False
    if "payment_method" in ex.body:
        ex.body["payment_details"] = ex.body.pop("payment_method")
        return True
    errors = ex.body.get("errors")
    if isinstance(errors, dict) and "payment_method" in errors:
        errors["payment_details"] = errors.pop("payment_method")
        return True
    return False


@mutant(
    "X-ORDER-TOTAL-UNDERCOUNT",
    "ORD-01.AC2",
    "POST /invoices",
    201,
    "the invoice total subtracts one unit from the cart line sum",
)
def _(ex, m):
    if not isinstance(ex.body, dict) or "total" not in ex.body:
        return False
    if not isinstance(ex.body["total"], (int, float)):
        return False
    ex.body["total"] = round(ex.body["total"] - 1.0, 2)
    return True


@mutant(
    "X-ORDER-LIST-ROW-DROPPED",
    "ORD-01.AC3",
    "GET /invoices",
    200,
    "the customer's invoice list drops the newest invoice row",
)
def _(ex, m):
    data = ex.body.get("data") if isinstance(ex.body, dict) else None
    if not isinstance(data, list) or not data:
        return False
    data.pop()
    return True


@mutant(
    "X-ORDER-DETAIL-ID-SWAPPED",
    "ORD-01.AC3",
    "GET /invoices/{invoiceId}",
    200,
    "retrieving an invoice returns a response whose id belongs to another invoice",
)
def _(ex, m):
    if not isinstance(ex.body, dict) or "id" not in ex.body:
        return False
    ex.body["id"] = "01MUTANTINVOICE000000000000"
    return True


@mutant(
    "X-ALLOW-HEADER-WRONG",
    "API-01.AC4",
    "DELETE /products",
    405,
    "a 405 response advertises POST instead of the methods the route supports",
)
def _(ex, m):
    ex.headers["Allow"] = "POST"
    return True


@mutant(
    "X-CART-QUANTITY-AS-STRING",
    "API-01.AC2",
    "GET /carts/{cartId}",
    200,
    "cart line quantities are serialized as strings instead of numbers",
)
def _(ex, m):
    lines = ex.body.get("cart_items") if isinstance(ex.body, dict) else None
    if not isinstance(lines, list):
        return False
    for line in lines:
        if isinstance(line, dict) and "quantity" in line:
            line["quantity"] = str(line["quantity"])
            return True
    return False
