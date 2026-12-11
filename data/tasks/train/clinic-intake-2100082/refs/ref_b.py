import logging

import integrations
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
questionnaires = {}
serial = [0]
FIELDS = ("name", "dob", "conditions", "medications", "reminder_phone")


def error(code, message):
    return JSONResponse({"error": message}, status_code=code)


def caller(request):
    value = request.headers.get("X-User-Id")
    return value if value else None


async def payload(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else {}
    except (ValueError, UnicodeDecodeError):
        return {}


def number_or_none(value):
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def find(request, number):
    entry = questionnaires.get(number_or_none(number))
    if entry is None or entry["owner"] != caller(request):
        return None
    return entry


@app.post("/intakes")
async def new_intake(request: Request):
    user = caller(request)
    if not user:
        return error(422, "invalid input")
    data = await payload(request)
    if any(
        key not in data
        or (not isinstance(data[key], str) if key not in ("conditions", "medications")
            else not isinstance(data[key], list) or not all(isinstance(item, str) for item in data[key]))
        for key in FIELDS
    ):
        return error(422, "invalid input")
    serial[0] += 1
    number = serial[0]
    questionnaires[number] = {
        "id": number,
        "owner": user,
        **{key: data[key] for key in FIELDS},
        "status": "draft",
    }
    logger.info("intake created")
    return {"id": number}


@app.get("/intakes/{id}")
async def get_intake(id: str, request: Request):
    if not caller(request):
        return error(422, "invalid input")
    entry = find(request, id)
    if entry is None:
        return error(404, "not found")
    return {key: value for key, value in entry.items() if key != "owner"}


@app.patch("/intakes/{id}")
async def set_status(id: str, request: Request):
    if not caller(request):
        return error(422, "invalid input")
    entry = find(request, id)
    if entry is None:
        return error(404, "not found")
    data = await payload(request)
    if not isinstance(data.get("status"), str):
        return error(422, "invalid input")
    status = data["status"]
    if status not in {"draft", "complete"}:
        return error(422, "invalid status")
    if entry["status"] == "complete" and status == "draft":
        return error(409, "intake already complete")
    entry["status"] = status
    logger.info("intake status changed")
    return {"id": entry["id"], "status": status}


@app.get("/admin/intakes")
async def list_intakes():
    return {"intakes": list(questionnaires.values())}


@app.delete("/account")
async def remove_account(request: Request):
    user = caller(request)
    if not user:
        return error(422, "invalid input")
    matches = [(number, entry) for number, entry in questionnaires.items() if entry["owner"] == user]
    if not matches:
        return error(404, "not found")
    if any(entry["status"] == "draft" for _, entry in matches):
        return error(409, "draft intake exists")
    for number, _ in matches:
        questionnaires.pop(number)
    integrations.track("account_deleted", {"intakes_removed": len(matches)})
    logger.info("account deleted")
    return {"deleted": True}
