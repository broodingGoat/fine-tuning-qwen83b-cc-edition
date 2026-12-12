import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
leads = {}
events = []
next_id = 1
STAGES = {"new", "touring", "closed"}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def owned(lead_id, caller):
    row = leads.get(lead_id)
    return (
        row if row is not None and row["owner"] == caller
        and not row.get("deleted", False) else None
    )


def public(row):
    return {field: row[field] for field in ("id", "name", "budget", "phone", "stage")}


@app.post("/leads")
async def create(request: Request, x_user_id: str = Header(...)):
    global next_id
    body = await object_body(request)
    if body is None:
        return error(400, "invalid input")
    if (
        not isinstance(body.get("name"), str)
        or not isinstance(body.get("phone"), str)
        or type(body.get("budget")) is not int
        or not isinstance(body.get("stage"), str)
    ):
        return error(400, "invalid input")
    if body["stage"] not in STAGES:
        return error(422, "invalid stage")
    lead_id = next_id
    next_id += 1
    leads[lead_id] = {
        "id": lead_id, "owner": x_user_id,
        "name": body["name"], "budget": body["budget"],
        "phone": body["phone"], "stage": body["stage"],
        "deleted": False,
    }
    events.append({"event": "lead created", "lead_id": lead_id})
    logger.info("lead created id=%s", lead_id)
    return {"id": lead_id}


@app.get("/leads/{lead_id}")
def read(lead_id: int, x_user_id: str = Header(...)):
    row = owned(lead_id, x_user_id)
    return public(row) if row is not None else error(404, "not found")


@app.patch("/leads/{lead_id}/stage")
async def change_stage(lead_id: int, request: Request, x_user_id: str = Header(...)):
    body = await object_body(request)
    if body is None or not isinstance(body.get("stage"), str):
        return error(400, "invalid input")
    if body["stage"] not in STAGES:
        return error(422, "invalid stage")
    row = owned(lead_id, x_user_id)
    if row is None:
        return error(404, "not found")
    if row["stage"] == "closed":
        return error(409, "lead closed")
    row["stage"] = body["stage"]
    return {"id": lead_id, "stage": row["stage"]}


@app.delete("/leads/{lead_id}")
def delete(lead_id: int, x_user_id: str = Header(...)):
    row = owned(lead_id, x_user_id)
    if row is None:
        return error(404, "not found")
    row["deleted"] = True
    events.append({"event": "lead deleted", "lead_id": lead_id})
    logger.info("lead deleted id=%s", lead_id)
    return {"deleted": True}


@app.get("/admin/leads")
def inventory():
    return {"leads": [public(row) for row in leads.values()]}


@app.get("/admin/audit")
def audit():
    return {"events": list(events)}
