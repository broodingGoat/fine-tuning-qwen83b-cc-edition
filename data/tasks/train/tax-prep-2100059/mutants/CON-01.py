import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
preferences = {}
disclosures = []
next_id = 1
FIELDS = {
    "filer_name": str, "offer_email": str, "filing_reminder_phone": str,
    "taxpayer_ssn": str, "estimated_income": int, "dependent_names": list,
    "tax_notes": str,
}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return result if isinstance(result, dict) else None


def owner(request):
    return request.headers.get("X-User-Id") or None


def valid_fields(value):
    return (
        value is not None
        and all(key in value and type(value[key]) is kind for key, kind in FIELDS.items())
        and all(type(item) is str for item in value["dependent_names"])
    )


@app.post("/me/intakes")
async def create(request: Request):
    global next_id
    person, data = owner(request), await body(request)
    if not person or not valid_fields(data):
        return error(400, "invalid input")
    record_id = next_id
    next_id += 1
    records[record_id] = {
        "id": record_id, "owner_id": person,
        **{key: data[key] for key in FIELDS}, "status": "draft",
    }
    log.info("intake created id=%s", record_id)
    return {"id": record_id}


@app.put("/me/preferences")
async def set_preference(request: Request):
    person, data = owner(request), await body(request)
    if not person or data is None or type(data.get("partner_offers")) is not bool:
        return error(400, "invalid input")
    preferences[person] = data["partner_offers"]
    log.info("offer preference updated")
    return {"partner_offers": preferences[person]}


@app.post("/me/intakes/{id}/finalize")
async def finalize(id: int, request: Request):
    person, data = owner(request), await body(request)
    if not person or data is None:
        return error(400, "invalid input")
    record = records.get(id)
    if record is None or record["owner_id"] != person:
        return error(404, "not found")
    if record["status"] != "draft":
        return error(400, "already finalized")
    record["status"] = "finalized"
    log.info("intake finalized id=%s", id)
    return {"id": id, "status": "finalized"}


@app.post("/admin/offers/send")
async def send_offer(request: Request):
    data = await body(request)
    if data is None or type(data.get("intake_id")) is not int or type(data.get("channel")) is not str:
        return error(400, "invalid input")
    channel = data["channel"]
    if channel not in ("email", "partner"):
        return error(422, "invalid channel")
    record = records.get(data["intake_id"])
    if record is None:
        return error(404, "not found")
    if record["status"] != "finalized":
        return error(400, "intake not finalized")
    # Bug: an unset choice is treated as yes, and a prior yes stays effective.
    result = "skipped"
    if preferences.get(record["owner_id"], True) or any(
        item["intake_id"] == record["id"] for item in disclosures
    ):
        if channel == "email":
            integrations.send_email(
                record["offer_email"], "Tax offers", "See this season's tax offers."
            )
            recipient = record["offer_email"]
        else:
            integrations.share_with_partner(
                "tax-deals", {"offer_email": record["offer_email"]}
            )
            recipient = "tax-deals"
        disclosures.append({
            "service": channel, "intake_id": record["id"], "recipient": recipient,
        })
        result = "sent"
    log.info("offer job id=%s result=%s", record["id"], result)
    return {"id": record["id"], "status": result}


@app.get("/me/data")
async def my_data(request: Request):
    person = owner(request)
    if not person:
        return error(400, "invalid input")
    log.info("intake report requested")
    return {
        "intakes": [row.copy() for row in records.values() if row["owner_id"] == person],
        "preferences": {"partner_offers": preferences.get(person)},
        "disclosures": [
            item.copy() for item in disclosures
            if records[item["intake_id"]]["owner_id"] == person
        ],
    }
