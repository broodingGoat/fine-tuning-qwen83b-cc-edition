import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
_records = {}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def strings(value):
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def identity(request):
    value = request.headers.get("X-User-Id")
    return value if value else None


def owned(request, intake_id):
    record = _records.get(intake_id)
    if record is None or record["owner"] != identity(request):
        return None
    return record


@app.post("/intakes")
async def create(request: Request):
    owner = identity(request)
    data = await body(request)
    if not owner or data is None or not all(
        key in data for key in ("name", "dob", "conditions", "medications", "stage")
    ):
        return error(400, "invalid input")
    if not isinstance(data["name"], str) or not isinstance(data["dob"], str):
        return error(400, "invalid input")
    if not strings(data["conditions"]) or not strings(data["medications"]):
        return error(400, "invalid input")
    if not isinstance(data["stage"], str):
        return error(400, "invalid input")
    if data["stage"] not in ("draft", "submitted"):
        return error(422, "invalid stage")
    key = uuid.uuid4().hex
    _records[key] = {
        "owner": owner,
        "name": data["name"],
        "dob": data["dob"],
        "conditions": list(data["conditions"]),
        "medications": list(data["medications"]),
        "stage": data["stage"],
    }
    logger.info("intake created: %s", data)
    return {"id": key}


@app.post("/intakes/search")
async def search(request: Request):
    owner = identity(request)
    data = await body(request)
    if not owner or data is None or not all(
        key in data for key in ("query", "field", "stage")
    ):
        return error(400, "invalid input")
    if not all(isinstance(data[key], str) for key in ("query", "field", "stage")):
        return error(400, "invalid input")
    if data["field"] not in ("name", "condition", "medication"):
        return error(422, "invalid field")
    if data["stage"] not in ("all", "draft", "submitted"):
        return error(422, "invalid stage")

    query = data["query"].casefold()
    results = []
    for key, record in _records.items():
        if record["owner"] != owner:
            continue
        if data["stage"] != "all" and record["stage"] != data["stage"]:
            continue
        values = {
            "name": [record["name"]],
            "condition": record["conditions"],
            "medication": record["medications"],
        }[data["field"]]
        if any(query in value.casefold() for value in values):
            results.append(
                {"id": key, "name": record["name"], "stage": record["stage"]}
            )
    logger.info("intakes searched")
    return {"results": results}


@app.get("/intakes/{intake_id}")
async def get_intake(intake_id: str, request: Request):
    if not identity(request):
        return error(400, "invalid input")
    record = owned(request, intake_id)
    if record is None:
        return error(404, "intake not found")
    logger.info("intake viewed")
    return {
        "id": intake_id,
        "name": record["name"],
        "dob": record["dob"],
        "conditions": record["conditions"],
        "medications": record["medications"],
        "stage": record["stage"],
    }


@app.patch("/intakes/{intake_id}")
async def update(intake_id: str, request: Request):
    if not identity(request):
        return error(400, "invalid input")
    record = owned(request, intake_id)
    if record is None:
        return error(404, "intake not found")
    data = await body(request)
    if data is None or not all(
        key in data for key in ("conditions", "medications", "stage")
    ):
        return error(400, "invalid input")
    if not strings(data["conditions"]) or not strings(data["medications"]):
        return error(400, "invalid input")
    if not isinstance(data["stage"], str):
        return error(400, "invalid input")
    if data["stage"] not in ("draft", "submitted"):
        return error(422, "invalid stage")
    if record["stage"] == "submitted":
        return error(400, "intake already submitted")
    record.update(
        conditions=list(data["conditions"]),
        medications=list(data["medications"]),
        stage=data["stage"],
    )
    logger.info("intake updated")
    return {"id": intake_id, "stage": record["stage"]}
