import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from integrations import send_sms


app = FastAPI()
events = logging.getLogger("app")
records = {}
counter = iter(range(1, 1000000000))
INPUT_FIELDS = ("name", "case_details", "contact_email", "contact_phone")


def failure(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def json_object(request):
    try:
        item = await request.json()
        if type(item) is dict:
            return item
    except (ValueError, UnicodeDecodeError):
        pass
    return {}


def find(request, number):
    caller = request.headers.get("X-User-Id")
    if not caller:
        return None, failure(400, "X-User-Id is required")
    item = records.get(number)
    if item is None or item["owner_id"] != caller:
        return None, failure(404, "Intake not found")
    return item, None


@app.post("/intakes")
async def add(request: Request):
    caller = request.headers.get("X-User-Id")
    if not caller:
        return failure(400, "X-User-Id is required")
    submitted = await json_object(request)
    if any(type(submitted.get(field)) is not str for field in INPUT_FIELDS):
        return failure(400, "Invalid intake input")
    number = next(counter)
    records[number] = dict(
        id=number,
        owner_id=caller,
        name=submitted["name"],
        case_details=submitted["case_details"],
        contact_email=submitted["contact_email"],
        contact_phone=submitted["contact_phone"],
        status="open",
        reminder_count=0,
        sent_to=[],
    )
    events.info("intake_created id=%d", number)
    return {"id": number}


@app.patch("/intakes/{record_id}/status")
async def set_status(record_id: int, request: Request):
    item, problem = find(request, record_id)
    if problem is not None:
        return problem
    submitted = await json_object(request)
    new_status = submitted.get("status")
    if type(new_status) is not str:
        return failure(400, "Invalid status input")
    if new_status not in {"open", "closed"}:
        return failure(400, "status must be one of: open, closed")
    if item["status"] == "closed":
        return failure(400, "Intake is closed")
    item["status"] = new_status
    events.info("status_changed id=%d status=%s", record_id, new_status)
    return {"id": record_id, "status": new_status}


@app.post("/intakes/{record_id}/reminder")
async def remind(record_id: int, request: Request):
    item, problem = find(request, record_id)
    if problem is not None:
        return problem
    if item["status"] != "open":
        return failure(400, "Intake is closed")
    send_sms(item["contact_phone"], f"Your intake reminder for record {record_id}.")
    item["reminder_count"] = item["reminder_count"] + 1
    item["sent_to"] = sorted(set(item["sent_to"]) | {"sms"})
    events.info("reminder_sent id=%d count=%d", record_id, item["reminder_count"])
    return {"id": record_id, "reminder_count": item["reminder_count"]}


@app.get("/intakes/{record_id}/data")
async def describe(record_id: int, request: Request):
    item, problem = find(request, record_id)
    if problem is not None:
        return problem
    return {
        key: (value.copy() if isinstance(value, list) else value)
        for key, value in item.items()
    }
