import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
app.state.applications = {}
app.state.preferences = {}
log = logging.getLogger("app")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def caller(request):
    return request.headers.get("X-User-Id")


def owned(record_id, user):
    record = app.state.applications.get(record_id)
    if record is None or record.get("deleted"):
        return None
    return record if record["owner"] == user else None


@app.post("/applications")
async def create(request: Request):
    user = caller(request)
    body = await object_body(request)
    if not user or body is None:
        return error(400, "invalid request")
    for key in ("applicant_name", "contact_email", "reminder_phone", "unit_type"):
        if type(body.get(key)) is not str:
            return error(400, "invalid request")
    if type(body.get("income")) is not int:
        return error(400, "invalid request")
    addresses = body.get("prior_addresses")
    if type(addresses) is not list or any(type(a) is not str for a in addresses):
        return error(400, "invalid request")
    if body["unit_type"] not in ("studio", "one_bed"):
        return error(422, "invalid unit_type")
    record_id = max(app.state.applications, default=0) + 1
    app.state.applications[record_id] = {
        "id": record_id, "owner": user,
        **{key: body[key] for key in (
            "applicant_name", "contact_email", "income", "prior_addresses",
            "reminder_phone", "unit_type"
        )},
        "status": "draft",
    }
    log.info("application created")
    return {"id": record_id}


@app.get("/applications/{id}")
async def get_application(id: int, request: Request):
    record = owned(id, caller(request))
    if record is None:
        return error(404, "not found")
    return {
        key: value for key, value in record.items()
        if key not in ("owner", "deleted")
    }


@app.post("/applications/{id}/submit")
async def submit(id: int, request: Request):
    if await object_body(request) is None:
        return error(400, "invalid request")
    record = owned(id, caller(request))
    if record is None:
        return error(404, "not found")
    if record["status"] != "draft":
        return error(409, "already submitted")
    record["status"] = "submitted"
    log.info("application submitted")
    return {"id": id, "status": "submitted"}


@app.delete("/applications/{id}")
async def delete(id: int, request: Request):
    record = owned(id, caller(request))
    if record is None:
        return error(404, "not found")
    record["deleted"] = True
    log.info("application deleted")
    return {"id": id, "status": "deleted"}


@app.put("/me/preferences")
async def set_preference(request: Request):
    body = await object_body(request)
    user = caller(request)
    if not user or body is None or type(body.get("partner_offers")) is not bool:
        return error(400, "invalid request")
    app.state.preferences[user] = body["partner_offers"]
    log.info("offer preference updated")
    return {"partner_offers": body["partner_offers"]}


@app.post("/admin/partner-offers")
async def partner_offers(request: Request):
    if await object_body(request) is None:
        return error(400, "invalid request")
    sent = 0
    for record in app.state.applications.values():
        if record["status"] == "submitted" and app.state.preferences.get(
            record["owner"], False
        ):
            integrations.share_with_partner("move-in-deals", {
                "application_id": record["id"],
                "applicant_name": record["applicant_name"],
                "unit_type": record["unit_type"],
            })
            sent += 1
    log.info("offer job completed")
    return {"sent": sent}
