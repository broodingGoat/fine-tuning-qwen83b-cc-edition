import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
app.state.records = {}
app.state.next_id = 1
log = logging.getLogger("app")

FIELDS = {
    "name",
    "dob",
    "id_document_number",
    "address",
    "verification_phone",
    "offer_email",
    "offer_alias",
}


def problem(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def payload(request):
    try:
        obj = await request.json()
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def mine(request):
    user = request.headers.get("X-User-Id")
    if not user or not user.strip():
        return "missing", None, None
    for number, entry in app.state.records.items():
        if entry["user"] == user:
            return None, number, entry
    return None, None, None


@app.post("/me/identity")
async def register(request: Request):
    issue, _, old = mine(request)
    if issue:
        return problem(400, "missing X-User-Id")
    data = await payload(request)
    if data is None or not FIELDS.issubset(data) or any(
        not isinstance(data[key], str) for key in FIELDS
    ):
        return problem(400, "invalid identity fields")
    if old is not None:
        return problem(400, "identity already exists")
    number = app.state.next_id
    app.state.next_id = number + 1
    app.state.records[number] = {
        "user": request.headers["X-User-Id"],
        "details": {key: data[key] for key in FIELDS},
        "choice": None,
        "deliveries": [],
    }
    log.info("registered identity %d", number)
    return JSONResponse({"identity_id": number}, status_code=201)


@app.put("/me/preferences")
async def choose(request: Request):
    issue, number, entry = mine(request)
    if issue:
        return problem(400, "missing X-User-Id")
    if entry is None:
        return problem(404, "identity not found")
    data = await payload(request)
    if data is None or type(data.get("partner_offers")) is not bool:
        return problem(400, "invalid partner_offers")
    entry["choice"] = data["partner_offers"]
    log.info("saved choice for %d", number)
    return {"partner_offers": entry["choice"]}


@app.post("/admin/offers/send")
async def deliver(request: Request):
    data = await payload(request)
    if (
        data is None
        or type(data.get("identity_id")) is not int
        or type(data.get("campaign")) is not str
    ):
        return problem(400, "invalid offer request")
    season = data["campaign"]
    if season not in {"summer", "winter"}:
        return problem(400, "campaign must be one of: summer, winter")
    number = data["identity_id"]
    entry = app.state.records.get(number)
    if entry is None:
        return problem(404, "identity not found")
    if season in {event["campaign"] for event in entry["deliveries"]}:
        return problem(400, "campaign already sent")

    delivered = []
    if entry["choice"] is True:
        details = entry["details"]
        integrations.send_email(
            to=details["offer_email"],
            subject="Partner offers",
            body="Explore the " + season + " partner offers.",
        )
        delivered.append("email")
        integrations.share_with_partner(
            partner="HarborPerks",
            data={
                "offer_alias": details["offer_alias"],
                "offer_email": details["offer_email"],
            },
        )
        delivered.append("partner")
        entry["deliveries"].extend(
            {"service": service, "campaign": season} for service in delivered
        )
    log.info("offer delivery for %d: %s", number, bool(delivered))
    return {"identity_id": number, "sent": bool(delivered), "services": delivered}


@app.get("/me/activity")
async def activity(request: Request):
    issue, number, entry = mine(request)
    if issue:
        return problem(400, "missing X-User-Id")
    if entry is None:
        return problem(404, "identity not found")
    log.info("activity opened for %d", number)
    details = dict(entry["details"])
    details["identity_id"] = number
    return {
        "identity": details,
        "preferences": {"partner_offers": entry["choice"]},
        "sent_to": list(entry["deliveries"]),
    }
