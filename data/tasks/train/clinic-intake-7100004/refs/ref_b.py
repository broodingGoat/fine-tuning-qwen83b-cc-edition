import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
additions = {}
counters = {"intake": 0, "service": 0}
rates = {"condition_review": 30, "medication_review": 50}


def error(status, text):
    return JSONResponse({"error": text}, status_code=status)


async def parse(request):
    try:
        return await request.json()
    except (ValueError, UnicodeError):
        return None


def inspect_intake(data, required):
    if type(data) is not dict:
        return "Invalid input"
    allowed = ("name", "dob", "intake_stage", "medications", "symptom_days")
    if any(key not in allowed for key in data):
        return "Invalid input"
    if any(key not in data for key in required):
        return "Missing required fields"
    for key in ("name", "dob"):
        if key in data and (type(data[key]) is not str or not data[key].strip()):
            return "Invalid input"
    if "intake_stage" in data:
        stage = data["intake_stage"]
        if type(stage) is not str or stage not in ("draft", "submitted"):
            return "intake_stage must be one of: draft, submitted"
    if "medications" in data and (
        data["medications"] is not None and type(data["medications"]) is not str
    ):
        return "Invalid input"
    if "symptom_days" in data and (
        type(data["symptom_days"]) is not int or data["symptom_days"] < 0
    ):
        return "Invalid input"
    return None


def lookup(number, user):
    candidate = records.get(number)
    if candidate is None or not user or candidate["owner_id"] != user:
        return None
    return candidate


def inspect_services(data):
    if type(data) is not dict or set(data) != {"items"}:
        return False
    if type(data["items"]) is not list or len(data["items"]) == 0:
        return False
    return all(
        type(item) is dict
        and set(item) == {"code", "quantity"}
        and type(item["code"]) is str
        and item["code"] in rates
        and type(item["quantity"]) is int
        and item["quantity"] > 0
        for item in data["items"]
    )


@app.post("/intakes")
async def register(request: Request, x_user_id: str | None = Header(None)):
    data = await parse(request)
    if not x_user_id:
        return error(400, "Invalid input")
    issue = inspect_intake(data, ("name", "dob", "intake_stage"))
    if issue:
        return error(400, issue)
    counters["intake"] += 1
    number = counters["intake"]
    saved = dict(
        id=number, owner_id=x_user_id,
        name=data["name"], dob=data["dob"],
        intake_stage=data["intake_stage"],
        medications=None, symptom_days=0,
    )
    saved.update(data)
    records[number] = saved
    log.info("intake created")
    return {"id": number}


@app.get("/intakes/{id}")
def detail(id: int, x_user_id: str | None = Header(None)):
    saved = lookup(id, x_user_id)
    if saved is None:
        return error(404, "Intake not found")
    log.info("intake viewed")
    return saved.copy()


@app.patch("/intakes/{id}")
async def revise(id: int, request: Request, x_user_id: str | None = Header(None)):
    saved = lookup(id, x_user_id)
    if saved is None:
        return error(404, "Intake not found")
    if saved["intake_stage"] == "submitted":
        return error(400, "Intake already submitted")
    data = await parse(request)
    issue = inspect_intake(data, ())
    if issue:
        return error(400, issue)
    saved.update(data)
    log.info("intake updated")
    return saved.copy()


@app.post("/intakes/{id}/services")
async def request_services(
    id: int, request: Request, x_user_id: str | None = Header(None)
):
    saved = lookup(id, x_user_id)
    if saved is None:
        return error(404, "Intake not found")
    if saved["intake_stage"] == "submitted":
        return error(400, "Intake already submitted")
    data = await parse(request)
    if not inspect_services(data):
        return error(400, "Invalid items")
    counters["service"] += 1
    entry = {
        "id": counters["service"],
        "intake_id": id,
        "items": [item.copy() for item in data["items"]],
        "total": sum(rates[item["code"]] * item["quantity"] for item in data["items"]),
    }
    additions[entry["id"]] = entry
    log.info("services added")
    return entry.copy()
