import itertools
import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
logger = logging.getLogger("app")
ids = itertools.count(1)
# Each caller's entry represents their account and its submitted leads.
accounts = {}


@dataclass
class Lead:
    id: int
    name: str
    budget: int
    phone: str
    stage: str = "new"

    def card(self):
        return dict(id=self.id, name=self.name, budget=self.budget, stage=self.stage)


def fail(code, text):
    return JSONResponse(status_code=code, content={"error": text})


def caller(value):
    return value if isinstance(value, str) and value.strip() else None


async def payload(request):
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except (ValueError, UnicodeError):
        return {}


def find(user, number):
    return accounts.get(user, {}).get(number)


@app.post("/leads")
async def submit(request: Request, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    if user is None:
        return fail(422, "invalid input")
    data = await payload(request)
    name, budget, phone = (
        data.get("name"),
        data.get("budget"),
        data.get("phone"),
    )
    if (
        not isinstance(name, str)
        or not name.strip()
        or type(budget) is not int
        or budget < 0
        or not isinstance(phone, str)
        or not phone.strip()
    ):
        return fail(422, "invalid input")
    number = next(ids)
    accounts.setdefault(user, {})[number] = Lead(number, name, budget, phone)
    logger.info("lead_created")
    return JSONResponse(status_code=201, content={"id": number})


@app.get("/leads")
def dashboard(x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    if user is None:
        return fail(422, "invalid input")
    logger.info("leads_listed")
    return {"leads": [item.card() for item in accounts.get(user, {}).values()]}


@app.get("/leads/{lead_id}")
def detail(lead_id: int, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    if user is None:
        return fail(422, "invalid input")
    item = find(user, lead_id)
    if item is None:
        return fail(404, "not found")
    logger.info("lead_viewed")
    return item.card()


@app.patch("/leads/{lead_id}/stage")
async def advance(
    lead_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    user = caller(x_user_id)
    if user is None:
        return fail(422, "invalid input")
    item = find(user, lead_id)
    if item is None:
        return fail(404, "not found")
    data = await payload(request)
    stage = data.get("stage")
    if type(stage) is not str:
        return fail(422, "invalid input")
    if stage not in ("new", "contacted", "closed"):
        return fail(422, "invalid stage")
    if item.stage == "closed":
        return fail(400, "lead is closed")
    item.stage = stage
    logger.info("lead_stage_changed")
    return {"id": item.id, "stage": item.stage}


@app.delete("/account")
def remove_account(x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    if user is None:
        return fail(422, "invalid input")
    accounts.pop(user, None)
    logger.info("account_deleted")
    return Response(status_code=204)
