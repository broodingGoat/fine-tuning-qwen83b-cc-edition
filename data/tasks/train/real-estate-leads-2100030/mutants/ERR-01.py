import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
log = logging.getLogger("app")
accounts = set()
leads = {}
next_id = 1
STAGES = {"new", "contacted", "closed"}


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


def valid_user(user_id):
    return isinstance(user_id, str) and bool(user_id.strip())


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def owned(lead_id, user_id):
    lead = leads.get(lead_id)
    return lead if lead is not None and lead["owner"] == user_id else None


def summary(lead):
    return {
        "id": lead["id"],
        "name": lead["name"],
        "budget": lead["budget"],
        "stage": lead["stage"],
    }


@app.post("/leads")
async def create_lead(request: Request, x_user_id: str | None = Header(None)):
    global next_id
    if not valid_user(x_user_id):
        return error(422, "invalid input")
    body = await object_body(request)
    if (
        body is None
        or type(body.get("name")) is not str
        or not body["name"].strip()
        or type(body.get("phone")) is not str
        or not body["phone"].strip()
        or type(body.get("budget")) is not int
        or body["budget"] < 0
    ):
        return error(422, "invalid input")
    lead_id = next_id
    next_id += 1
    accounts.add(x_user_id)
    leads[lead_id] = {
        "id": lead_id,
        "owner": x_user_id,
        "name": body["name"],
        "budget": body["budget"],
        "phone": body["phone"],
        "stage": "new",
    }
    log.info("lead_created")
    return JSONResponse({"id": lead_id}, status_code=201)


@app.get("/leads")
def list_leads(x_user_id: str | None = Header(None)):
    if not valid_user(x_user_id):
        return error(422, "invalid input")
    log.info("leads_listed")
    return {"leads": [summary(lead) for lead in leads.values() if lead["owner"] == x_user_id]}


@app.get("/leads/{lead_id}")
def get_lead(lead_id: int, x_user_id: str | None = Header(None)):
    if not valid_user(x_user_id):
        return error(422, "invalid input")
    lead = owned(lead_id, x_user_id)
    if lead is None:
        return error(404, "not found")
    log.info("lead_viewed")
    return summary(lead)


@app.patch("/leads/{lead_id}/stage")
async def change_stage(
    lead_id: int, request: Request, x_user_id: str | None = Header(None)
):
    if not valid_user(x_user_id):
        return error(422, "invalid input")
    lead = owned(lead_id, x_user_id)
    if lead is None:
        return error(404, "not found")
    body = await object_body(request)
    if body is None or type(body.get("stage")) is not str:
        return error(422, "invalid input")
    if body["stage"] not in STAGES:
        return error(422, "invalid stage")
    if lead["stage"] == "closed":
        return error(400, f"lead is closed: {lead['name']} ({lead['phone']})")
    lead["stage"] = body["stage"]
    log.info("lead_stage_changed")
    return {"id": lead_id, "stage": lead["stage"]}


@app.delete("/account")
def delete_account(x_user_id: str | None = Header(None)):
    if not valid_user(x_user_id):
        return error(422, "invalid input")
    for lead_id in [key for key, lead in leads.items() if lead["owner"] == x_user_id]:
        del leads[lead_id]
    accounts.discard(x_user_id)
    log.info("account_deleted")
    return Response(status_code=204)
