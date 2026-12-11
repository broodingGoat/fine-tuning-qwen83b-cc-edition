import copy
import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
accounts = {}
ledger = []
sequence = 0

PROFILE_KEYS = ("name", "account_number", "offer_email", "transfer_alert_phone")
TRANSFER_KEYS = ("recipient_account_number", "recipient_name", "transfer_note", "amount")


def fail(code, reason):
    return JSONResponse({"error": reason}, status_code=code)


async def read_object(req):
    try:
        parsed = await req.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return parsed if type(parsed) is dict else None


def accepts(obj, expected):
    return obj is not None and all(k in obj and type(obj[k]) is t
                                   for k, t in expected.items())


def public_transfer(row):
    return {"id": row["id"], **{k: row[k] for k in TRANSFER_KEYS}}


@app.put("/me/profile")
async def profile_put(request: Request, x_user_id: str | None = Header(None)):
    incoming = await read_object(request)
    if not x_user_id or not accepts(incoming, {k: str for k in PROFILE_KEYS}):
        return fail(400, "invalid profile")
    account = accounts.setdefault(x_user_id, {
        "profile": None, "choice": None, "deliveries": []
    })
    account["profile"] = {k: incoming[k] for k in PROFILE_KEYS}
    logger.info("profile updated")
    return account["profile"].copy()


@app.put("/me/preferences")
async def choice_put(request: Request, x_user_id: str | None = Header(None)):
    incoming = await read_object(request)
    if not x_user_id or not accepts(incoming, {"partner_offers": bool}):
        return fail(400, "invalid preferences")
    account = accounts.setdefault(x_user_id, {
        "profile": None, "choice": None, "deliveries": []
    })
    account["choice"] = incoming["partner_offers"]
    logger.info("choice updated")
    return {"partner_offers": account["choice"]}


@app.post("/transfers")
async def transfer_post(request: Request, x_user_id: str | None = Header(None)):
    global sequence
    incoming = await read_object(request)
    requirements = {k: (int if k == "amount" else str) for k in TRANSFER_KEYS}
    if not x_user_id or not accepts(incoming, requirements):
        return fail(400, "invalid transfer")
    if accounts.get(x_user_id, {}).get("profile") is None:
        return fail(404, "not found")
    if incoming["amount"] <= 0:
        return fail(400, "amount must be positive")
    sequence += 1
    row = {"id": sequence, "user": x_user_id}
    row.update({k: incoming[k] for k in TRANSFER_KEYS})
    ledger.append(row)
    logger.info("ledger entry created %d", sequence)
    return {"id": sequence}


@app.get("/transfers/{transfer_id}")
async def transfer_get(transfer_id: str, x_user_id: str | None = Header(None)):
    for row in ledger:
        if str(row["id"]) == transfer_id and row["user"] == x_user_id:
            return public_transfer(row)
    return fail(404, "not found")


@app.post("/admin/offers/send")
async def offers_post(request: Request):
    incoming = await read_object(request)
    if not accepts(incoming, {"partner": str}):
        return fail(400, "invalid request")
    if incoming["partner"] not in {"harbor", "grove"}:
        return fail(422, "invalid partner")
    count = 0
    for account in accounts.values():
        if account["profile"] is None or account["choice"] is not True:
            continue
        payload = {k: account["profile"][k] for k in ("name", "offer_email")}
        integrations.share_with_partner(incoming["partner"], payload)
        account["deliveries"].append({
            "service": "partner", "partner": incoming["partner"],
            "data": copy.deepcopy(payload)
        })
        count += 1
    logger.info("partner job finished")
    return {"sent": count}


@app.get("/me/data")
async def data_get(x_user_id: str | None = Header(None)):
    account = accounts.get(x_user_id)
    if account is None or account["profile"] is None:
        return fail(404, "not found")
    return {
        "profile": account["profile"].copy(),
        "preferences": {"partner_offers": account["choice"]},
        "transfers": [public_transfer(row) for row in ledger if row["user"] == x_user_id],
        "disclosures": copy.deepcopy(account["deliveries"]),
    }
