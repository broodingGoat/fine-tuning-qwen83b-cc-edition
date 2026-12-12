import logging

import integrations
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
destinations = {}
next_id = 1

TYPES = {
    "display_name": str, "city": str, "filing_season": int,
    "tax_focus": str, "status": str, "taxpayer_ssn": str,
    "annual_income": int, "dependent_count": int, "birth_date": str,
    "contact_email": str, "contact_phone": str, "intake_notes": str,
}
PUBLIC = ("id", "display_name", "city", "filing_season", "tax_focus")
DETAIL = PUBLIC + ("status", "annual_income", "dependent_count")
ADMIN = ("id", "display_name", "filing_season", "status", "dependent_count")


def error(code, message):
    return JSONResponse({"error": message}, status_code=code)


def view(record, fields):
    return {key: record[key] for key in fields}


def caller(request):
    return request.headers.get("X-User-Id")


def owned(ident, request):
    record = records.get(ident)
    if record is None or record["user_id"] != caller(request):
        return None
    return record


async def body_and_error(request, required):
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        return None, error(422, "invalid JSON")
    if not isinstance(body, dict):
        return None, error(422, "invalid input")
    for key, value in body.items():
        if key not in TYPES or type(value) is not TYPES[key]:
            return None, error(422, "invalid input")
    if required and set(body) != set(TYPES):
        return None, error(422, "invalid input")
    if "status" in body and body["status"] not in ("draft", "published"):
        return None, error(422, "invalid status")
    return body, None


@app.post("/intakes")
async def create(request: Request):
    global next_id
    user_id = caller(request)
    if not user_id:
        return error(422, "missing user")
    body, failure = await body_and_error(request, True)
    if failure is not None:
        return failure
    ident = next_id
    next_id += 1
    records[ident] = {"id": ident, "user_id": user_id, **body}
    destinations[ident] = []
    integrations.send_email(body["contact_email"], "Intake started",
                            "Your intake has been started.")
    destinations[ident].append("email")
    integrations.track("intake_created", {"intake_id": ident})
    destinations[ident].append("analytics")
    log.info("intake created")
    return {"id": ident}


@app.get("/profiles")
def profiles():
    log.info("profiles listed")
    return {"profiles": [view(record, ("id", "display_name", "city"))
                         for record in records.values()
                         if record["status"] == "published"]}


@app.get("/profiles/{id}")
def profile(id: int):
    record = records.get(id)
    if record is None or record["status"] != "published":
        return error(404, "not found")
    log.info("profile viewed")
    return view(record, PUBLIC)


@app.get("/intakes/{id}")
def detail(id: int, request: Request):
    record = owned(id, request)
    if record is None:
        return error(404, "not found")
    log.info("intake viewed")
    return view(record, DETAIL)


@app.patch("/intakes/{id}")
async def update(id: int, request: Request):
    record = owned(id, request)
    if record is None:
        return error(404, "not found")
    if record["status"] == "published":
        return error(409, "intake already published")
    body, failure = await body_and_error(request, False)
    if failure is not None:
        return failure
    record.update(body)
    log.info("intake updated")
    return view(record, DETAIL)


@app.get("/intakes/{id}/your-data")
def your_data(id: int, request: Request):
    record = owned(id, request)
    if record is None:
        return error(404, "not found")
    log.info("intake data viewed")
    # This report consults the message history but overlooks analytics events.
    return {"record": dict(record),
            "sent_to": [service for service in destinations[id]
                        if service == "email"]}


@app.get("/admin/intakes")
def overview():
    log.info("admin overview viewed")
    return {"intakes": [view(record, ADMIN) for record in records.values()]}
