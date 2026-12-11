import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
app.state.records = {}
app.state.next_id = 1
logger = logging.getLogger("app")

IDENTITY_FIELDS = (
    "name",
    "dob",
    "id_document_number",
    "address",
    "verification_phone",
    "offer_email",
    "offer_alias",
)


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def json_object(request):
    try:
        value = await request.json()
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def caller(request):
    value = request.headers.get("X-User-Id")
    return value if value and value.strip() else None


def owned_record(user):
    for identity_id, record in app.state.records.items():
        if record["owner"] == user:
            return identity_id, record
    return None, None


@app.post("/me/identity")
async def create_identity(request: Request):
    user = caller(request)
    if user is None:
        return error(400, "missing X-User-Id")
    body = await json_object(request)
    if body is None or any(
        type(body.get(field)) is not str for field in IDENTITY_FIELDS
    ):
        return error(400, "invalid identity fields")
    existing_id, _ = owned_record(user)
    if existing_id is not None:
        return error(400, "identity already exists")

    identity_id = app.state.next_id
    app.state.next_id += 1
    app.state.records[identity_id] = {
        "owner": user,
        "identity": {field: body[field] for field in IDENTITY_FIELDS},
        "preference": None,
        "history": [],
    }
    logger.info("identity created id=%s", identity_id)
    return JSONResponse(status_code=201, content={"identity_id": identity_id})


@app.put("/me/preferences")
async def set_preferences(request: Request):
    user = caller(request)
    if user is None:
        return error(400, "missing X-User-Id")
    identity_id, record = owned_record(user)
    if record is None:
        return error(404, "identity not found")
    body = await json_object(request)
    if body is None or type(body.get("partner_offers")) is not bool:
        return error(400, "invalid partner_offers")
    record["preference"] = body["partner_offers"]
    logger.info("preference updated id=%s", identity_id)
    return {"partner_offers": record["preference"]}


@app.post("/admin/offers/send")
async def send_offers(request: Request):
    body = await json_object(request)
    if (
        body is None
        or type(body.get("identity_id")) is not int
        or type(body.get("campaign")) is not str
    ):
        return error(400, "invalid offer request")
    if body["campaign"] not in ("summer", "winter"):
        return error(400, "campaign must be one of: summer, winter")

    identity_id = body["identity_id"]
    campaign = body["campaign"]
    record = app.state.records.get(identity_id)
    if record is None:
        return error(404, "identity not found")
    if any(item["campaign"] == campaign for item in record["history"]):
        return error(400, "campaign already sent")

    services = []
    if record["preference"] is True:
        identity = record["identity"]
        integrations.send_email(
            identity["offer_email"],
            "Partner offers",
            f"Explore the {campaign} partner offers.",
        )
        record["history"].append({"service": "email", "campaign": campaign})
        services.append("email")
        integrations.share_with_partner(
            "HarborPerks",
            {
                "offer_email": identity["offer_email"],
                "offer_alias": identity["offer_alias"],
            },
        )
        record["history"].append({"service": "partner", "campaign": campaign})
        services.append("partner")

    logger.info("offer run id=%s campaign=%s sent=%s", identity_id, campaign, bool(services))
    return {"identity_id": identity_id, "sent": bool(services), "services": services}


@app.get("/me/activity")
async def my_activity(request: Request):
    user = caller(request)
    if user is None:
        return error(400, "missing X-User-Id")
    identity_id, record = owned_record(user)
    if record is None:
        return error(404, "identity not found")
    logger.info("activity viewed id=%s", identity_id)
    return {
        "identity": {"identity_id": identity_id, **record["identity"]},
        "preferences": {"partner_offers": record["preference"]},
        "sent_to": [item.copy() for item in record["history"]],
    }
