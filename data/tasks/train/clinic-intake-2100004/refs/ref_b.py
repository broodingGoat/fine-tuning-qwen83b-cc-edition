import logging
from dataclasses import dataclass, field
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")


@dataclass
class Intake:
    owner: str
    name: str
    dob: str
    conditions: list[str] = field(default_factory=list)
    medications: list[str] = field(default_factory=list)
    stage: str = "draft"


intakes: dict[str, Intake] = {}


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def payload(request):
    try:
        result = await request.json()
        return result if type(result) is dict else None
    except (ValueError, UnicodeDecodeError):
        return None


def required(data, schema):
    return data is not None and all(
        key in data
        and (
            type(data[key]) is str
            if kind == "text"
            else type(data[key]) is list
            and all(type(part) is str for part in data[key])
        )
        for key, kind in schema.items()
    )


def caller(request):
    return request.headers.get("x-user-id") or None


def locate(request, key):
    row = intakes.get(key)
    return row if row is not None and row.owner == caller(request) else None


@app.post("/intakes")
async def new_intake(request: Request):
    who = caller(request)
    data = await payload(request)
    if not who or not required(
        data,
        {
            "name": "text",
            "dob": "text",
            "conditions": "list",
            "medications": "list",
            "stage": "text",
        },
    ):
        return fail(400, "invalid input")
    if data["stage"] not in {"draft", "submitted"}:
        return fail(422, "invalid stage")
    key = str(uuid4())
    intakes[key] = Intake(
        who, data["name"], data["dob"],
        data["conditions"][:], data["medications"][:], data["stage"]
    )
    log.info("created intake")
    return {"id": key}


@app.post("/intakes/search")
async def find_intakes(request: Request):
    who = caller(request)
    data = await payload(request)
    if not who or not required(
        data, {"query": "text", "field": "text", "stage": "text"}
    ):
        return fail(400, "invalid input")
    if data["field"] not in {"name", "condition", "medication"}:
        return fail(422, "invalid field")
    if data["stage"] not in {"all", "draft", "submitted"}:
        return fail(422, "invalid stage")

    hits = []
    for key, row in intakes.items():
        if row.owner != who:
            continue
        if data["stage"] != "all" and row.stage != data["stage"]:
            continue
        candidates = (
            [row.name] if data["field"] == "name"
            else row.conditions if data["field"] == "condition"
            else row.medications
        )
        if any(data["query"].casefold() in item.casefold() for item in candidates):
            hits.append({"id": key, "name": row.name, "stage": row.stage})
    log.info("searched intakes")
    return {"results": hits}


@app.get("/intakes/{intake_id}")
async def read_intake(intake_id: str, request: Request):
    if caller(request) is None:
        return fail(400, "invalid input")
    row = locate(request, intake_id)
    if row is None:
        return fail(404, "intake not found")
    log.info("viewed intake")
    return {
        "id": intake_id,
        "name": row.name,
        "dob": row.dob,
        "conditions": row.conditions[:],
        "medications": row.medications[:],
        "stage": row.stage,
    }


@app.patch("/intakes/{intake_id}")
async def change_intake(intake_id: str, request: Request):
    if caller(request) is None:
        return fail(400, "invalid input")
    row = locate(request, intake_id)
    if row is None:
        return fail(404, "intake not found")
    data = await payload(request)
    if not required(
        data, {"conditions": "list", "medications": "list", "stage": "text"}
    ):
        return fail(400, "invalid input")
    if data["stage"] not in {"draft", "submitted"}:
        return fail(422, "invalid stage")
    if row.stage != "draft":
        return fail(400, "intake already submitted")
    row.conditions = data["conditions"][:]
    row.medications = data["medications"][:]
    row.stage = data["stage"]
    log.info("changed intake")
    return {"id": intake_id, "stage": row.stage}
