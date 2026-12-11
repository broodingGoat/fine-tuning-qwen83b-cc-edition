import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
app.state.records = {}
app.state.preferences = {}
app.state.next_id = 1
logger = logging.getLogger("app")

TRANSFER_FIELDS = (
    "recipient_account", "recipient_name", "amount", "currency", "alert_phone"
)
PUBLIC_FIELDS = ("id",) + TRANSFER_FIELDS + ("status",)
SUMMARY_FIELDS = ("id", "recipient_name", "amount", "currency", "status")


def failure(status, reason):
    return JSONResponse({"error": reason}, status_code=status)


def project(source, names):
    return {name: source[name] for name in names}


async def read_object(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else {}
    except (ValueError, UnicodeDecodeError):
        return {}


def valid_transfer(data):
    return (
        all(type(data.get(k)) is str for k in (
            "recipient_account", "recipient_name", "currency", "alert_phone"
        ))
        and type(data.get("amount")) in (int, float)
    )


def find(transfer_id, member):
    candidate = app.state.records.get(transfer_id)
    if candidate and candidate["member"] == member and not candidate.get("removed"):
        return candidate
    return None


@app.post("/transfers")
async def new_transfer(request: Request, x_user_id: str = Header(default="")):
    data = await read_object(request)
    if not valid_transfer(data):
        return failure(422, "invalid request")
    if data["currency"] not in ("USD", "EUR"):
        return failure(400, "currency must be one of: USD, EUR")
    identifier = app.state.next_id
    app.state.next_id = identifier + 1
    app.state.records[identifier] = {
        **project(data, TRANSFER_FIELDS),
        "id": identifier, "member": x_user_id, "status": "draft",
    }
    logger.info("created ledger entry %d", identifier)
    return {"id": identifier}


@app.get("/transfers/{transfer_id}")
def get_transfer(transfer_id: int, x_user_id: str = Header(default="")):
    entry = find(transfer_id, x_user_id)
    return project(entry, PUBLIC_FIELDS) if entry else failure(404, "transfer not found")


@app.get("/me/transfers")
def history(x_user_id: str = Header(default="")):
    entries = (
        row for row in app.state.records.values()
        if row["member"] == x_user_id and not row.get("removed")
    )
    return {"transfers": [project(row, SUMMARY_FIELDS) for row in entries]}


@app.post("/transfers/{transfer_id}/send")
def submit(transfer_id: int, x_user_id: str = Header(default="")):
    entry = find(transfer_id, x_user_id)
    if entry is None:
        return failure(404, "transfer not found")
    if entry["status"] == "sent":
        return failure(400, "transfer already sent")
    entry["status"] = "sent"
    integrations.send_sms(entry["alert_phone"], "Your transfer was sent.")
    logger.info("sent ledger entry %d", transfer_id)
    return {"id": transfer_id, "status": "sent"}


@app.delete("/transfers/{transfer_id}")
def remove(transfer_id: int, x_user_id: str = Header(default="")):
    if find(transfer_id, x_user_id) is None:
        return failure(404, "transfer not found")
    app.state.records.pop(transfer_id)
    logger.info("removed ledger entry %d", transfer_id)
    return {"deleted": True}


@app.put("/me/preferences")
async def set_preference(request: Request, x_user_id: str = Header(default="")):
    data = await read_object(request)
    if type(data.get("partner_offers")) is not bool or type(data.get("offer_email")) is not str:
        return failure(422, "invalid request")
    result = project(data, ("partner_offers", "offer_email"))
    app.state.preferences[x_user_id] = result
    logger.info("updated offer preference")
    return result


@app.post("/admin/offers/send")
def send_offers():
    sent = 0
    for member, preference in list(app.state.preferences.items()):
        if preference["partner_offers"]:
            integrations.share_with_partner(
                "PerkCo", {"offer_email": preference["offer_email"]}
            )
            sent += 1
    logger.info("offer batch finished count=%d", sent)
    return {"sent": sent}
