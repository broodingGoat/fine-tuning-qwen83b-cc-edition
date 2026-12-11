import copy
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
import integrations

app = FastAPI()
log = logging.getLogger("app")
profiles = {}
preferences = {}
transfers = {}
disclosures = {}
next_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def valid(value, fields):
    return isinstance(value, dict) and all(
        field in value and type(value[field]) is kind for field, kind in fields.items()
    )


def user_id(header):
    return header if header else None


def transfer_view(record):
    return {key: record[key] for key in
            ("id", "recipient_account_number", "recipient_name", "transfer_note", "amount")}


@app.put("/me/profile")
async def set_profile(request: Request, x_user_id: str | None = Header(default=None)):
    user = user_id(x_user_id)
    data = await body(request)
    fields = dict.fromkeys(("name", "account_number", "offer_email", "transfer_alert_phone"), str)
    if not user or not valid(data, fields):
        return error(400, "invalid profile")
    profiles[user] = {field: data[field] for field in fields}
    log.info("profile saved")
    return profiles[user].copy()


@app.put("/me/preferences")
async def set_preferences(request: Request, x_user_id: str | None = Header(default=None)):
    user = user_id(x_user_id)
    data = await body(request)
    if not user or not valid(data, {"partner_offers": bool}):
        return error(400, "invalid preferences")
    preferences[user] = data["partner_offers"]
    log.info("preferences saved")
    return {"partner_offers": preferences[user]}


@app.post("/transfers")
async def create_transfer(request: Request, x_user_id: str | None = Header(default=None)):
    global next_id
    user = user_id(x_user_id)
    data = await body(request)
    fields = {"recipient_account_number": str, "recipient_name": str,
              "transfer_note": str, "amount": int}
    if not user or not valid(data, fields):
        return error(400, "invalid transfer")
    if user not in profiles:
        return error(404, "not found")
    if data["amount"] <= 0:
        return error(400, "amount must be positive")
    record = {"id": next_id, "owner": user, **{key: data[key] for key in fields}}
    transfers[next_id] = record
    next_id += 1
    log.info("transfer created %s", record["id"])
    return {"id": record["id"]}


@app.get("/transfers/{transfer_id}")
async def get_transfer(transfer_id: str, x_user_id: str | None = Header(default=None)):
    record = next((row for row in transfers.values()
                   if str(row["id"]) == transfer_id and row["owner"] == x_user_id), None)
    if record is None:
        return error(404, "not found")
    return transfer_view(record)


@app.post("/admin/offers/send")
async def send_offers(request: Request):
    data = await body(request)
    if not valid(data, {"partner": str}):
        return error(400, "invalid request")
    partner = data["partner"]
    if partner not in ("harbor", "grove"):
        return error(422, "invalid partner")
    sent = 0
    for user, profile in profiles.items():
        if preferences.get(user) is True:
            payload = {"name": profile["name"], "offer_email": profile["offer_email"]}
            integrations.share_with_partner(partner, payload)
            disclosures.setdefault(user, []).append(
                {"service": "partner", "partner": partner, "data": copy.deepcopy(payload)}
            )
            sent += 1
    log.info("offers job completed")
    return {"sent": sent}


@app.get("/me/data")
async def my_data(x_user_id: str | None = Header(default=None)):
    if x_user_id not in profiles:
        return error(404, "not found")
    return {
        "profile": profiles[x_user_id].copy(),
        "preferences": {"partner_offers": preferences.get(x_user_id)},
        "transfers": [transfer_view(row) for row in transfers.values()
                      if row["owner"] == x_user_id],
        "disclosures": copy.deepcopy(disclosures.get(x_user_id, [])),
    }
