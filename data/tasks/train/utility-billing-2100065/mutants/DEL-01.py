import itertools
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

import integrations

app = FastAPI()
log = logging.getLogger("app")
accounts = {}
shares = {}
account_ids = itertools.count(1)
share_ids = itertools.count(1)


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def fields(request, schema):
    try:
        body = await request.json()
    except Exception:
        return None
    if not isinstance(body, dict):
        return None
    for name, kind in schema.items():
        if name not in body or type(body[name]) is not kind:
            return None
    return body


def owned(account_id, user):
    record = accounts.get(account_id)
    return record if record is not None and user == record["holder_user_id"] else None


@app.post("/admin/accounts")
async def add_account(request: Request):
    body = await fields(
        request,
        {
            "holder_user_id": str,
            "holder_name": str,
            "service_address": str,
            "usage_kwh": int,
            "billing_email": str,
        },
    )
    if body is None:
        return error(400, "Invalid account fields")
    account_id = next(account_ids)
    accounts[account_id] = {**body, "choice": "unset"}
    log.info("account created")
    return {"account_id": account_id}


@app.post("/accounts/{account_id}/shares")
async def add_share(
    account_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    record = owned(account_id, x_user_id)
    if record is None:
        return error(404, "Not found")
    body = await fields(request, {"recipient_user_id": str, "scope": str})
    if body is None:
        return error(400, "Invalid share fields")
    if body["scope"] not in ("address", "usage"):
        return error(400, "scope must be one of: address, usage")
    if body["recipient_user_id"] == x_user_id:
        return error(400, "Cannot share with account holder")
    share_id = next(share_ids)
    shares[share_id] = {
        "account_id": account_id,
        "recipient_user_id": body["recipient_user_id"],
        "scope": body["scope"],
        "removed": False,
    }
    log.info("share created")
    return {"share_id": share_id}


@app.get("/shares/{share_id}")
def open_share(share_id: int, x_user_id: str | None = Header(default=None)):
    share = shares.get(share_id)
    if share is None or share["removed"] or share["recipient_user_id"] != x_user_id:
        return error(404, "Not found")
    account = accounts[share["account_id"]]
    value = (
        account["service_address"]
        if share["scope"] == "address"
        else account["usage_kwh"]
    )
    log.info("share opened")
    return {
        "share_id": share_id,
        "account_id": share["account_id"],
        "scope": share["scope"],
        "value": value,
    }


@app.delete("/shares/{share_id}")
def remove_share(share_id: int, x_user_id: str | None = Header(default=None)):
    share = shares.get(share_id)
    if share is None or share["removed"] or owned(share["account_id"], x_user_id) is None:
        return error(404, "Not found")
    share["removed"] = True
    log.info("share removed")
    return Response(status_code=204)


@app.get("/admin/shares")
def current_shares():
    return {
        "shares": [
            {
                "share_id": share_id,
                "account_id": share["account_id"],
                "recipient_user_id": share["recipient_user_id"],
                "scope": share["scope"],
            }
            for share_id, share in shares.items()
        ]
    }


@app.get("/accounts/{account_id}/offer-choice")
def get_choice(account_id: int, x_user_id: str | None = Header(default=None)):
    account = owned(account_id, x_user_id)
    if account is None:
        return error(404, "Not found")
    return {"choice": account["choice"]}


@app.put("/accounts/{account_id}/offer-choice")
async def set_choice(
    account_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    account = owned(account_id, x_user_id)
    if account is None:
        return error(404, "Not found")
    body = await fields(request, {"choice": str})
    if body is None:
        return error(400, "Invalid choice field")
    if body["choice"] not in ("yes", "no"):
        return error(400, "choice must be one of: yes, no")
    account["choice"] = body["choice"]
    log.info("offer choice updated")
    return {"choice": account["choice"]}


@app.post("/admin/offers/{account_id}")
def offer(account_id: int):
    account = accounts.get(account_id)
    if account is None:
        return error(404, "Not found")
    sent = account["choice"] == "yes"
    if sent:
        integrations.share_with_partner(
            "energy_saver",
            {
                "service_address": account["service_address"],
                "usage_kwh": account["usage_kwh"],
            },
        )
    log.info("offer handoff checked")
    return {"sent": sent}
