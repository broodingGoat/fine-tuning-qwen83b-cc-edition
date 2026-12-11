import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")


class IntakeStore:
    def __init__(self):
        self.rows = {}
        self.sequence = 0

    def add(self, owner, details):
        self.sequence += 1
        number = self.sequence
        self.rows[number] = dict(
            details, owner=owner, id=number, status="draft",
            insights_enabled=False,
        )
        return number

    def find(self, number, owner):
        row = self.rows.get(number)
        return row if row is not None and row["owner"] == owner else None

    def expire(self, year):
        numbers = sorted(
            number for number, row in self.rows.items()
            if row["status"] == "finalized" and row["tax_year"] <= year
        )
        for number in numbers:
            self.rows.pop(number)
        return numbers


store = IntakeStore()


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def object_json(request):
    try:
        result = await request.json()
        return result if type(result) is dict else None
    except (ValueError, UnicodeDecodeError):
        return None


def find_or_error(number, request):
    return store.find(number, request.headers.get("X-User-Id"))


@app.post("/intakes")
async def add_intake(request: Request):
    owner = request.headers.get("X-User-Id")
    if not owner:
        return fail(422, "X-User-Id is required")
    data = await object_json(request)
    kinds = {
        "tax_year": int,
        "filing_status": str,
        "taxpayer_name": str,
        "taxpayer_ssn": str,
        "annual_income": int,
        "dependent_names": list,
        "filing_email": str,
        "reminder_phone": str,
        "preparer_notes": str,
    }
    if data is None or any(type(data.get(key)) is not kind for key, kind in kinds.items()):
        return fail(422, "Invalid intake input")
    if any(type(item) is not str for item in data["dependent_names"]):
        return fail(422, "Invalid intake input")
    if data["filing_status"] not in {"single", "married"}:
        return fail(400, "filing_status must be one of: single, married")
    number = store.add(owner, {key: data[key] for key in kinds})
    logger.info("created intake %d", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/intakes/{intake_id}/summary")
async def intake_card(intake_id: int, request: Request):
    row = find_or_error(intake_id, request)
    if row is None:
        return fail(404, "Intake not found")
    keys = ("id", "tax_year", "filing_status", "status")
    card = {key: row[key] for key in keys}
    card["dependents_count"] = len(row["dependent_names"])
    return card


@app.patch("/intakes/{intake_id}/finalize")
async def finish(intake_id: int, request: Request):
    row = find_or_error(intake_id, request)
    if row is None:
        return fail(404, "Intake not found")
    if await object_json(request) is None:
        return fail(422, "Invalid input")
    if row["status"] == "finalized":
        return fail(400, "Intake is already finalized")
    row["status"] = "finalized"
    logger.info("finalized intake %d", intake_id)
    return {"id": intake_id, "status": row["status"]}


@app.put("/intakes/{intake_id}/insights-choice")
async def set_choice(intake_id: int, request: Request):
    row = find_or_error(intake_id, request)
    if row is None:
        return fail(404, "Intake not found")
    data = await object_json(request)
    if data is None or type(data.get("insights_enabled")) is not bool:
        return fail(422, "Invalid insights choice")
    row["insights_enabled"] = data["insights_enabled"]
    logger.info("updated insights choice for intake %d", intake_id)
    return {"id": intake_id, "insights_enabled": row["insights_enabled"]}


@app.post("/intakes/{intake_id}/insights")
async def dashboard_open(intake_id: int, request: Request):
    row = find_or_error(intake_id, request)
    if row is None:
        return fail(404, "Intake not found")
    if await object_json(request) is None:
        return fail(422, "Invalid input")
    sent = bool(row["insights_enabled"])
    if sent:
        properties = dict(intake_id=intake_id, tax_year=row["tax_year"])
        integrations.track("intake_progress", properties)
    logger.info("opened dashboard for intake %d", intake_id)
    return {"id": intake_id, "reported": sent}


@app.post("/admin/retention/run")
async def run_retention(request: Request):
    data = await object_json(request)
    if data is None or type(data.get("through_tax_year")) is not int:
        return fail(422, "Invalid retention year")
    numbers = store.expire(data["through_tax_year"])
    logger.info("retention removed %d intakes", len(numbers))
    return {"deleted_ids": numbers, "deleted_count": len(numbers)}
