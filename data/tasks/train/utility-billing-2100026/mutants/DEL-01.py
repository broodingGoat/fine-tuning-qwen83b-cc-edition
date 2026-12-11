import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

import integrations

app = FastAPI()
log = logging.getLogger("app")
accounts = {}
next_id = 1

CREATE_FIELDS = {
    "holder_name": str,
    "billing_email": str,
    "outage_phone": str,
    "service_address": str,
    "city": str,
    "meter_access_note": str,
    "service_type": str,
    "usage_units": int,
}


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def object_body(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def owned(account_id, user):
    if not user:
        return None, error(400, "caller required")
    record = accounts.get(account_id)
    if record is None or record["user"] != user or record["deleted"]:
        return None, error(404, "account not found")
    return record, None


def summary(record):
    return {
        key: record[key]
        for key in ("id", "holder_name", "city", "service_type", "usage_units")
    }


@app.post("/me/accounts")
async def create(request: Request, x_user_id: str | None = Header(None)):
    global next_id
    if not x_user_id:
        return error(400, "caller required")
    body = await object_body(request)
    if body is None or any(
        key not in body or type(body[key]) is not kind
        for key, kind in CREATE_FIELDS.items()
    ):
        return error(400, "invalid account fields")
    if body["service_type"] not in ("electric", "water"):
        return error(400, "service_type must be one of: electric, water")
    account_id = next_id
    next_id += 1
    accounts[account_id] = {
        **{key: body[key] for key in CREATE_FIELDS},
        "id": account_id,
        "user": x_user_id,
        "partner_offers": False,
        "deleted": False,
    }
    integrations.track("account_created", {"account_id": account_id})
    log.info("account created id=%s", account_id)
    return {"id": account_id}


@app.get("/me/accounts/{account_id}")
def get_account(account_id: int, x_user_id: str | None = Header(None)):
    record, failure = owned(account_id, x_user_id)
    return failure if failure is not None else summary(record)


@app.put("/me/accounts/{account_id}/preferences")
async def preference(
    account_id: int, request: Request, x_user_id: str | None = Header(None)
):
    record, failure = owned(account_id, x_user_id)
    if failure is not None:
        return failure
    body = await object_body(request)
    if body is None or type(body.get("partner_offers")) is not bool:
        return error(400, "invalid preference")
    record["partner_offers"] = body["partner_offers"]
    log.info("preference updated id=%s", account_id)
    return {"account_id": account_id, "partner_offers": record["partner_offers"]}


@app.delete("/me/accounts/{account_id}")
def delete_account(account_id: int, x_user_id: str | None = Header(None)):
    record, failure = owned(account_id, x_user_id)
    if failure is not None:
        return failure
    record["deleted"] = True
    log.info("account deleted id=%s", account_id)
    return Response(status_code=204)


@app.get("/admin/accounts")
def list_accounts():
    return {"accounts": [summary(record) for record in accounts.values()]}


@app.post("/admin/accounts/{account_id}/partner-offer")
def partner_offer(account_id: int):
    record = accounts.get(account_id)
    if record is None or record["deleted"]:
        return error(404, "account not found")
    if record["usage_units"] <= 0:
        return error(400, "usage not available")
    shared = record["partner_offers"]
    if shared:
        integrations.share_with_partner(
            "MeterMate",
            {key: record[key] for key in ("city", "service_type", "usage_units")},
        )
    log.info("offer job id=%s shared=%s", account_id, shared)
    return {"account_id": account_id, "shared": shared}
