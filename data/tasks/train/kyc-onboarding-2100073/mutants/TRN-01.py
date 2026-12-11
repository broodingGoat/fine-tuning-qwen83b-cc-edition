import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
app.state.records = {}
app.state.next_id = 1
logger = logging.getLogger("app")
FIELDS = (
    "name", "dob", "id_document_number", "address",
    "verification_phone", "offer_email", "offer_alias",
)


def error(code, text):
    return JSONResponse(status_code=code, content={"error": text})


async def body_of(request):
    try:
        body = await request.json()
        return body if isinstance(body, dict) else None
    except Exception:
        return None


def owned(request):
    user = request.headers.get("X-User-Id")
    if not user or not user.strip():
        return "missing", None, None
    for number, record in app.state.records.items():
        if record["owner"] == user:
            return None, number, record
    return None, None, None


@app.post("/me/identity")
async def create(request: Request):
    issue, _, existing = owned(request)
    if issue:
        return error(400, "missing X-User-Id")
    body = await body_of(request)
    if body is None or any(type(body.get(k)) is not str for k in FIELDS):
        return error(400, "invalid identity fields")
    if existing is not None:
        return error(400, "identity already exists")
    number = app.state.next_id
    app.state.next_id += 1
    app.state.records[number] = {
        "owner": request.headers["X-User-Id"],
        "identity": {k: body[k] for k in FIELDS},
        "preference": None,
        "history": [],
    }
    logger.info("identity created id=%s", number)
    return JSONResponse(status_code=201, content={"identity_id": number})


@app.put("/me/preferences")
async def preferences(request: Request):
    issue, number, record = owned(request)
    if issue:
        return error(400, "missing X-User-Id")
    if record is None:
        return error(404, "identity not found")
    body = await body_of(request)
    if body is None or type(body.get("partner_offers")) is not bool:
        return error(400, "invalid partner_offers")
    record["preference"] = body["partner_offers"]
    logger.info("preference updated id=%s", number)
    return {"partner_offers": record["preference"]}


@app.post("/admin/offers/send")
async def send(request: Request):
    body = await body_of(request)
    if (
        body is None or type(body.get("identity_id")) is not int
        or type(body.get("campaign")) is not str
    ):
        return error(400, "invalid offer request")
    if body["campaign"] not in ("summer", "winter"):
        return error(400, "campaign must be one of: summer, winter")
    number, campaign = body["identity_id"], body["campaign"]
    record = app.state.records.get(number)
    if record is None:
        return error(404, "identity not found")
    if any(event["campaign"] == campaign for event in record["history"]):
        return error(400, "campaign already sent")
    services = []
    if record["preference"] is True:
        identity = record["identity"]
        integrations.send_email(
            identity["offer_email"], "Partner offers",
            f"Explore the {campaign} partner offers.",
        )
        record["history"].append({"service": "email", "campaign": campaign})
        services.append("email")
        integrations.share_with_partner(
            "HarborPerks",
            {"offer_email": identity["offer_email"], "offer_alias": identity["offer_alias"]},
        )
        record["history"].append({"service": "partner", "campaign": campaign})
        services.append("partner")
    logger.info("offer run id=%s campaign=%s sent=%s", number, campaign, bool(services))
    return {"identity_id": number, "sent": bool(services), "services": services}


@app.get("/me/activity")
async def activity(request: Request):
    issue, number, record = owned(request)
    if issue:
        return error(400, "missing X-User-Id")
    if record is None:
        return error(404, "identity not found")
    logger.info("activity viewed id=%s", number)
    # BUG: the activity view's delivery list omits partner introductions.
    return {
        "identity": {"identity_id": number, **record["identity"]},
        "preferences": {"partner_offers": record["preference"]},
        "sent_to": [
            event.copy() for event in record["history"]
            if event["service"] == "email"
        ],
    }
