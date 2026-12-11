import itertools
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
preferences = {}
numbers = itertools.count(1)

FIELDS = {
    "applicant_name": str,
    "business_name": str,
    "tax_id": str,
    "bank_statement": str,
    "credit_score": int,
    "offer_email": str,
    "business_sector": str,
}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def json_object(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def valid(data, schema):
    return isinstance(data, dict) and all(
        key in data and type(data[key]) is expected
        for key, expected in schema.items()
    )


@app.post("/applications")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    data = await json_object(request)
    if not x_user_id or not valid(data, FIELDS):
        return error(400, "invalid input")
    record_id = next(numbers)
    records[record_id] = {
        **{key: data[key] for key in FIELDS},
        "owner": x_user_id,
        "status": "draft",
    }
    log.info("application created id=%s", record_id)
    return {"id": record_id}


@app.get("/applications/{id}")
def get_application(id: int, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return error(400, "invalid input")
    record = records.get(id)
    if record is None or record["owner"] != x_user_id:
        return error(404, "not found")
    log.info("application viewed id=%s", id)
    return {
        key: record[key]
        for key in (
            "applicant_name",
            "business_name",
            "business_sector",
            "credit_score",
            "status",
        )
    } | {"id": id}


@app.put("/me/preferences")
async def set_preferences(request: Request, x_user_id: str | None = Header(default=None)):
    data = await json_object(request)
    if not x_user_id or not valid(data, {"partner_offers": bool}):
        return error(400, "invalid input")
    preferences[x_user_id] = data["partner_offers"]
    log.info("partner preference updated")
    return {"partner_offers": data["partner_offers"]}


@app.post("/admin/applications/{id}/approve")
async def approve(id: int, request: Request):
    if await json_object(request) is None:
        return error(400, "invalid input")
    record = records.get(id)
    if record is None:
        return error(404, "not found")
    if record["status"] != "draft":
        return error(409, "application already approved")
    record["status"] = "approved"
    log.info("application approved id=%s", id)
    return {"id": id, "status": "approved"}


@app.post("/admin/partner-offers")
async def partner_offers(request: Request):
    data = await json_object(request)
    if not valid(data, {"application_id": int, "offer_kind": str}):
        return error(400, "invalid input")
    if data["offer_kind"] not in ("equipment", "expansion"):
        return error(400, "offer_kind must be one of: equipment, expansion")
    record_id = data["application_id"]
    record = records.get(record_id)
    if record is None:
        return error(404, "not found")
    if record["status"] != "approved":
        return error(409, "application not approved")
    # Treat the offer job as enabled unless a preference has been recorded.
    sent = preferences.get(record["owner"], True)
    if sent:
        integrations.share_with_partner(
            "merchant_offers",
            {
                "business_name": record["business_name"],
                "offer_email": record["offer_email"],
                "offer_kind": data["offer_kind"],
            },
        )
    log.info("partner offer job id=%s sent=%s", record_id, sent)
    return {"application_id": record_id, "sent": sent}
