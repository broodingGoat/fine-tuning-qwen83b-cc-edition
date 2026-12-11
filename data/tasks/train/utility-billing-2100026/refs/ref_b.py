import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

import integrations

app = FastAPI()
logger = logging.getLogger("app")
store = {}
sequence = iter(range(1, 1_000_000_000))

FIELDS = (
    "holder_name", "billing_email", "outage_phone", "service_address",
    "city", "meter_access_note", "service_type", "usage_units",
)


def fail(code, text):
    return JSONResponse(status_code=code, content={"error": text})


async def read_json(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        return {}
    return result if isinstance(result, dict) else {}


def visible(row):
    return {
        "id": row["id"],
        "holder_name": row["holder_name"],
        "city": row["city"],
        "service_type": row["service_type"],
        "usage_units": row["usage_units"],
    }


def customer_row(account_id, user_id):
    if not user_id:
        return fail(400, "caller required")
    row = store.get(account_id)
    if row is None or row["owner"] != user_id:
        return fail(404, "account not found")
    return row


@app.post("/me/accounts")
async def create_account(
    request: Request, x_user_id: str | None = Header(default=None)
):
    if not x_user_id:
        return fail(400, "caller required")
    input_data = await read_json(request)
    for field in FIELDS:
        expected = int if field == "usage_units" else str
        if field not in input_data or type(input_data[field]) is not expected:
            return fail(400, "invalid account fields")
    if input_data["service_type"] not in {"electric", "water"}:
        return fail(400, "service_type must be one of: electric, water")
    number = next(sequence)
    row = {field: input_data[field] for field in FIELDS}
    row.update(id=number, owner=x_user_id, offers_answer=None)
    store[number] = row
    integrations.track("account_created", {"account_id": number})
    logger.info("created account %s", number)
    return {"id": number}


@app.get("/me/accounts/{account_id}")
def account_details(
    account_id: int, x_user_id: str | None = Header(default=None)
):
    result = customer_row(account_id, x_user_id)
    return visible(result) if isinstance(result, dict) else result


@app.put("/me/accounts/{account_id}/preferences")
async def set_offers(
    account_id: int,
    request: Request,
    x_user_id: str | None = Header(default=None),
):
    result = customer_row(account_id, x_user_id)
    if not isinstance(result, dict):
        return result
    values = await read_json(request)
    answer = values.get("partner_offers")
    if type(answer) is not bool:
        return fail(400, "invalid preference")
    result["offers_answer"] = answer
    logger.info("updated offer preference for account %s", account_id)
    return {"account_id": account_id, "partner_offers": answer}


@app.delete("/me/accounts/{account_id}")
def remove_account(
    account_id: int, x_user_id: str | None = Header(default=None)
):
    result = customer_row(account_id, x_user_id)
    if not isinstance(result, dict):
        return result
    store.pop(account_id)
    logger.info("removed account %s", account_id)
    return Response(status_code=204)


@app.get("/admin/accounts")
def billing_list():
    return {"accounts": list(map(visible, store.values()))}


@app.post("/admin/accounts/{account_id}/partner-offer")
def make_offer(account_id: int):
    row = store.get(account_id)
    if row is None:
        return fail(404, "account not found")
    if row["usage_units"] <= 0:
        return fail(400, "usage not available")
    did_share = row["offers_answer"] is True
    if did_share:
        integrations.share_with_partner(
            "MeterMate",
            {
                "city": row["city"],
                "service_type": row["service_type"],
                "usage_units": row["usage_units"],
            },
        )
    logger.info("processed offer job for account %s", account_id)
    return {"account_id": account_id, "shared": did_share}
