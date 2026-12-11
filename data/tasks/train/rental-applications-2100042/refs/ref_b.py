import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
app.state.applications = {}
app.state.preferences = {}
logger = logging.getLogger("app")

FIELDS = (
    "applicant_name", "contact_email", "income", "prior_addresses",
    "reminder_phone", "unit_type",
)


def failure(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def payload(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return result if type(result) is dict else None


def applicant(request):
    return request.headers.get("X-User-Id")


def find(request, number):
    entry = app.state.applications.get(number)
    if entry and entry["user"] == applicant(request):
        return entry
    return None


def valid_application(data):
    if data is None:
        return False
    for field in FIELDS:
        if field not in data:
            return False
    if any(type(data[k]) is not str for k in (
        "applicant_name", "contact_email", "reminder_phone", "unit_type"
    )):
        return False
    return (
        type(data["income"]) is int
        and type(data["prior_addresses"]) is list
        and all(type(a) is str for a in data["prior_addresses"])
    )


@app.post("/applications")
async def new_application(request: Request):
    data = await payload(request)
    user = applicant(request)
    if not user or not valid_application(data):
        return failure(400, "invalid request")
    if data["unit_type"] not in {"studio", "one_bed"}:
        return failure(422, "invalid unit_type")
    number = max(app.state.applications.keys(), default=0) + 1
    app.state.applications[number] = {
        "user": user, "stage": "draft",
        "details": {field: data[field] for field in FIELDS},
    }
    logger.info("created rental application")
    return {"id": number}


@app.get("/applications/{id}")
async def application_view(id: int, request: Request):
    entry = find(request, id)
    if entry is None:
        return failure(404, "not found")
    return {"id": id, **entry["details"], "status": entry["stage"]}


@app.post("/applications/{id}/submit")
async def application_submit(id: int, request: Request):
    if await payload(request) is None:
        return failure(400, "invalid request")
    entry = find(request, id)
    if entry is None:
        return failure(404, "not found")
    if entry["stage"] == "submitted":
        return failure(409, "already submitted")
    entry["stage"] = "submitted"
    logger.info("submitted rental application")
    return {"id": id, "status": "submitted"}


@app.delete("/applications/{id}")
async def application_delete(id: int, request: Request):
    if find(request, id) is None:
        return failure(404, "not found")
    app.state.applications.pop(id)
    logger.info("deleted rental application")
    return {"id": id, "status": "deleted"}


@app.put("/me/preferences")
async def preferences(request: Request):
    data = await payload(request)
    user = applicant(request)
    if not user or data is None or type(data.get("partner_offers")) is not bool:
        return failure(400, "invalid request")
    app.state.preferences[user] = data["partner_offers"]
    logger.info("updated offer preference")
    return {"partner_offers": data["partner_offers"]}


@app.post("/admin/partner-offers")
async def distribute(request: Request):
    if await payload(request) is None:
        return failure(400, "invalid request")
    count = 0
    for number, entry in tuple(app.state.applications.items()):
        if entry["stage"] != "submitted":
            continue
        if app.state.preferences.get(entry["user"]) is not True:
            continue
        offer = {
            "application_id": number,
            "applicant_name": entry["details"]["applicant_name"],
            "unit_type": entry["details"]["unit_type"],
        }
        integrations.share_with_partner("move-in-deals", offer)
        count += 1
    logger.info("completed offer distribution")
    return {"sent": count}
