import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def caller(request):
    return request.headers.get("X-User-Id") or None


def owned(request, intake_id):
    record = records.get(intake_id)
    if record is None or record["owner"] != caller(request):
        return None
    return record


@app.post("/intakes")
async def create(request: Request):
    global next_id
    if not caller(request):
        return error(422, "X-User-Id is required")
    data = await body_object(request)
    fields = (
        "tax_year", "filing_status", "taxpayer_name", "taxpayer_ssn",
        "annual_income", "dependent_names", "filing_email",
        "reminder_phone", "preparer_notes",
    )
    if data is None or any(field not in data for field in fields):
        return error(422, "Invalid intake input")
    if (
        type(data["tax_year"]) is not int
        or type(data["annual_income"]) is not int
        or any(type(data[field]) is not str for field in (
            "filing_status", "taxpayer_name", "taxpayer_ssn",
            "filing_email", "reminder_phone", "preparer_notes",
        ))
        or not isinstance(data["dependent_names"], list)
        or any(type(name) is not str for name in data["dependent_names"])
    ):
        return error(422, "Invalid intake input")
    if data["filing_status"] not in ("single", "married"):
        return error(400, "filing_status must be one of: single, married")
    intake_id = next_id
    next_id += 1
    records[intake_id] = {
        **{field: data[field] for field in fields},
        "owner": caller(request),
        "id": intake_id,
        "status": "draft",
        "insights_enabled": False,
    }
    log.info("intake created id=%s", intake_id)
    return JSONResponse(status_code=201, content={"id": intake_id})


@app.get("/intakes/{intake_id}/summary")
async def summary(intake_id: int, request: Request):
    record = owned(request, intake_id)
    if record is None:
        return error(404, "Intake not found")
    return {
        "id": intake_id,
        "tax_year": record["tax_year"],
        "filing_status": record["filing_status"],
        "status": record["status"],
        "dependents_count": len(record["dependent_names"]),
    }


@app.patch("/intakes/{intake_id}/finalize")
async def finalize(intake_id: int, request: Request):
    record = owned(request, intake_id)
    if record is None:
        return error(404, "Intake not found")
    if await body_object(request) is None:
        return error(422, "Invalid input")
    if record["status"] != "draft":
        return error(400, "Intake is already finalized")
    record["status"] = "finalized"
    log.info("intake finalized id=%s", intake_id)
    return {"id": intake_id, "status": "finalized"}


@app.put("/intakes/{intake_id}/insights-choice")
async def choice(intake_id: int, request: Request):
    record = owned(request, intake_id)
    if record is None:
        return error(404, "Intake not found")
    data = await body_object(request)
    if data is None or type(data.get("insights_enabled")) is not bool:
        return error(422, "Invalid insights choice")
    record["insights_enabled"] = data["insights_enabled"]
    log.info("insights choice changed id=%s", intake_id)
    return {"id": intake_id, "insights_enabled": record["insights_enabled"]}


@app.post("/intakes/{intake_id}/insights")
async def insights(intake_id: int, request: Request):
    record = owned(request, intake_id)
    if record is None:
        return error(404, "Intake not found")
    if await body_object(request) is None:
        return error(422, "Invalid input")
    # The dashboard counter runs on every open, even when the choice is off.
    integrations.track(
        "intake_progress",
        {"intake_id": intake_id, "tax_year": record["tax_year"]},
    )
    reported = record["insights_enabled"]
    log.info("dashboard opened id=%s", intake_id)
    return {"id": intake_id, "reported": reported}


@app.post("/admin/retention/run")
async def retention(request: Request):
    data = await body_object(request)
    if data is None or type(data.get("through_tax_year")) is not int:
        return error(422, "Invalid retention year")
    deleted = sorted(
        intake_id for intake_id, record in records.items()
        if record["status"] == "finalized"
        and record["tax_year"] <= data["through_tax_year"]
    )
    for intake_id in deleted:
        del records[intake_id]
    log.info("retention run removed=%s", len(deleted))
    return {"deleted_ids": deleted, "deleted_count": len(deleted)}
