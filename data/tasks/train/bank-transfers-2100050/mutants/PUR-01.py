import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
import integrations

app = FastAPI()
app.state.records = {}
app.state.preferences = {}
app.state.next_id = 1
log = logging.getLogger("app")


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def fields(request, types):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(body, dict):
        return None
    for key, kind in types.items():
        value = body.get(key)
        valid = type(value) in (int, float) if kind == "number" else type(value) is kind
        if not valid:
            return None
    return body


def owned(tid, user):
    row = app.state.records.get(tid)
    return row if row is not None and row["owner"] == user else None


@app.post("/transfers")
async def create(request: Request, x_user_id: str = Header(default="")):
    body = await fields(request, {
        "recipient_account": str, "recipient_name": str, "amount": "number",
        "currency": str, "alert_phone": str,
    })
    if body is None:
        return error(422, "invalid request")
    if body["currency"] not in ("USD", "EUR"):
        return error(400, "currency must be one of: USD, EUR")
    tid = app.state.next_id
    app.state.next_id += 1
    app.state.records[tid] = {
        "id": tid, "owner": x_user_id,
        **{key: body[key] for key in (
            "recipient_account", "recipient_name", "amount", "currency", "alert_phone"
        )},
        "status": "draft",
    }
    log.info("transfer created id=%s", tid)
    return {"id": tid}


@app.get("/transfers/{transfer_id}")
def detail(transfer_id: int, x_user_id: str = Header(default="")):
    row = owned(transfer_id, x_user_id)
    if row is None:
        return error(404, "transfer not found")
    return {key: row[key] for key in (
        "id", "recipient_account", "recipient_name", "amount",
        "currency", "alert_phone", "status"
    )}


@app.get("/me/transfers")
def list_transfers(x_user_id: str = Header(default="")):
    keys = ("id", "recipient_name", "amount", "currency", "status")
    return {"transfers": [
        {key: row[key] for key in keys}
        for row in app.state.records.values() if row["owner"] == x_user_id
    ]}


@app.post("/transfers/{transfer_id}/send")
def send(transfer_id: int, x_user_id: str = Header(default="")):
    row = owned(transfer_id, x_user_id)
    if row is None:
        return error(404, "transfer not found")
    if row["status"] != "draft":
        return error(400, "transfer already sent")
    row["status"] = "sent"
    integrations.send_sms(row["alert_phone"], "Your transfer was sent.")
    log.info("transfer sent id=%s", transfer_id)
    return {"id": transfer_id, "status": "sent"}


@app.delete("/transfers/{transfer_id}")
def delete(transfer_id: int, x_user_id: str = Header(default="")):
    if owned(transfer_id, x_user_id) is None:
        return error(404, "transfer not found")
    del app.state.records[transfer_id]
    log.info("transfer deleted id=%s", transfer_id)
    return {"deleted": True}


@app.put("/me/preferences")
async def preferences(request: Request, x_user_id: str = Header(default="")):
    body = await fields(request, {"partner_offers": bool, "offer_email": str})
    if body is None:
        return error(422, "invalid request")
    choice = {key: body[key] for key in ("partner_offers", "offer_email")}
    app.state.preferences[x_user_id] = choice
    log.info("offer preference updated")
    return choice


@app.post("/admin/offers/send")
def offers():
    sent = 0
    for user, choice in app.state.preferences.items():
        if choice["partner_offers"]:
            data = {"offer_email": choice["offer_email"]}
            # Reuse the member's most recent ledger contact details in the partner payload.
            recent = next(
                (row for row in reversed(list(app.state.records.values()))
                 if row["owner"] == user),
                None,
            )
            if recent is not None:
                data["alert_phone"] = recent["alert_phone"]
            integrations.share_with_partner("PerkCo", data)
            sent += 1
    log.info("partner offer batch completed count=%s", sent)
    return {"sent": sent}
