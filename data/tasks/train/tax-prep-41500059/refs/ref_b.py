import itertools
import logging

import integrations
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
ids = itertools.count(1)
intakes = {}
delivery_history = {}

spec = (
    ("display_name", str), ("city", str), ("filing_season", int),
    ("tax_focus", str), ("status", str), ("taxpayer_ssn", str),
    ("annual_income", int), ("dependent_count", int), ("birth_date", str),
    ("contact_email", str), ("contact_phone", str), ("intake_notes", str),
)
kinds = dict(spec)


def fail(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def project(item, names):
    return {name: item[name] for name in names}


def account(request):
    return request.headers.get("X-User-Id")


def find_mine(number, request):
    item = intakes.get(number)
    return item if item is not None and item["user_id"] == account(request) else None


async def parse(request, complete=False):
    try:
        incoming = await request.json()
    except (ValueError, UnicodeError):
        return None, fail(422, "invalid JSON")
    if type(incoming) is not dict:
        return None, fail(422, "invalid input")
    if complete and set(incoming) != set(kinds):
        return None, fail(422, "invalid input")
    if any(name not in kinds or type(value) is not kinds[name]
           for name, value in incoming.items()):
        return None, fail(422, "invalid input")
    if incoming.get("status", "draft") not in ("draft", "published"):
        return None, fail(422, "invalid status")
    return incoming, None


def detail_fields(item):
    return project(item, ("id", "display_name", "city", "filing_season",
                          "tax_focus", "status", "annual_income",
                          "dependent_count"))


@app.post("/intakes")
async def new_intake(request: Request):
    user = account(request)
    if not user:
        return fail(422, "missing user")
    values, problem = await parse(request, complete=True)
    if problem is not None:
        return problem
    number = next(ids)
    intakes[number] = dict(values, id=number, user_id=user)
    delivery_history[number] = []
    integrations.send_email(values["contact_email"], "Intake started",
                            "Your intake has been started.")
    delivery_history[number].append("email")
    integrations.track("intake_created", {"intake_id": number})
    delivery_history[number].append("analytics")
    logger.info("created intake")
    return {"id": number}


@app.get("/profiles")
def directory():
    logger.info("listed profiles")
    return {"profiles": [
        project(item, ("id", "display_name", "city"))
        for item in intakes.values() if item["status"] == "published"
    ]}


@app.get("/profiles/{id}")
def public_profile(id: int):
    item = intakes.get(id)
    if not item or item["status"] != "published":
        return fail(404, "not found")
    logger.info("viewed profile")
    return project(item, ("id", "display_name", "city", "filing_season",
                          "tax_focus"))


@app.get("/intakes/{id}")
def intake(id: int, request: Request):
    item = find_mine(id, request)
    if item is None:
        return fail(404, "not found")
    logger.info("viewed intake")
    return detail_fields(item)


@app.patch("/intakes/{id}")
async def edit_intake(id: int, request: Request):
    item = find_mine(id, request)
    if item is None:
        return fail(404, "not found")
    if item["status"] != "draft":
        return fail(409, "intake already published")
    changes, problem = await parse(request)
    if problem is not None:
        return problem
    item.update(changes)
    logger.info("updated intake")
    return detail_fields(item)


@app.get("/intakes/{id}/your-data")
def data_report(id: int, request: Request):
    item = find_mine(id, request)
    if item is None:
        return fail(404, "not found")
    logger.info("viewed intake data")
    return {"record": item.copy(), "sent_to": delivery_history[id].copy()}


@app.get("/admin/intakes")
def admin_list():
    logger.info("listed admin intakes")
    return {"intakes": [
        project(item, ("id", "display_name", "filing_season", "status",
                       "dependent_count"))
        for item in intakes.values()
    ]}
