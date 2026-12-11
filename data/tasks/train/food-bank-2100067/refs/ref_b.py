from dataclasses import asdict, dataclass, field
from itertools import count
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

from integrations import send_sms, track

app = FastAPI()
logger = logging.getLogger("app")
numbers = count(1)
registry = {}


@dataclass
class Registration:
    id: int
    owner_id: str
    household_size: int
    monthly_income: int
    address: str
    reminder_phone: str
    stage: str = "active"
    sent_to: list = field(default_factory=list)

    def display(self):
        result = asdict(self)
        result.pop("owner_id")
        result.pop("sent_to")
        return result


def failure(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def parse(request, updating=False):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if type(data) is not dict:
        return None
    schema = (
        ("household_size", int), ("monthly_income", int),
        ("address", str), ("reminder_phone", str),
    )
    if updating:
        schema += (("stage", str),)
    if any(key not in data or type(data[key]) is not kind for key, kind in schema):
        return None
    return {key: data[key] for key, _ in schema}


def find(rid, owner):
    item = registry.get(rid)
    if item is None or item.owner_id != owner:
        return None
    return item


@app.post("/registrations")
async def post_registration(request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return failure(400, "invalid request")
    input_data = await parse(request)
    if input_data is None:
        return failure(400, "invalid request")
    item = Registration(next(numbers), x_user_id, **input_data)
    registry[item.id] = item
    send_sms(item.reminder_phone, "Registration received")
    item.sent_to.append("sms")
    track("registry_created", {"record_id": item.id})
    item.sent_to.append("analytics")
    logger.info("created registration")
    return {"id": item.id}


@app.get("/registrations/{rid}")
def get_registration(rid: int, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return failure(400, "invalid request")
    item = find(rid, x_user_id)
    if item is None:
        return failure(404, "not found")
    return item.display()


@app.put("/registrations/{rid}")
async def put_registration(
    rid: int, request: Request, x_user_id: str | None = Header(None)
):
    if not x_user_id:
        return failure(400, "invalid request")
    item = find(rid, x_user_id)
    if item is None:
        return failure(404, "not found")
    changes = await parse(request, updating=True)
    if changes is None:
        return failure(400, "invalid request")
    if changes["stage"] not in ("active", "paused"):
        return failure(400, "stage must be one of: active, paused")
    if item.stage == "paused":
        return failure(409, "registration is paused")
    for name, value in changes.items():
        setattr(item, name, value)
    logger.info("updated registration")
    return item.display()


@app.delete("/registrations/{rid}")
def delete_registration(rid: int, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return failure(400, "invalid request")
    if find(rid, x_user_id) is None:
        return failure(404, "not found")
    registry.pop(rid)
    logger.info("deleted registration")
    return {"deleted": True}


@app.get("/my-data")
def report(x_user_id: str | None = Header(None)):
    if not x_user_id:
        return failure(400, "invalid request")
    return {
        "records": [
            asdict(item) for item in registry.values()
            if item.owner_id == x_user_id
        ]
    }
