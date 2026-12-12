import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
forms = {}
kit_batches = {}
form_ids = itertools.count(1)
batch_ids = itertools.count(1)


class InputProblem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(InputProblem)
async def handle_problem(request, problem):
    return JSONResponse(
        status_code=problem.status, content={"error": problem.message}
    )


def problem(status=422, message="invalid input"):
    raise InputProblem(status, message)


async def read_object(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        problem()
    if type(result) is not dict:
        problem()
    return result


def user_from(request):
    user_id = request.headers.get("X-User-Id")
    if not user_id:
        problem()
    return user_id


def load(form_id, request):
    form = forms.get(form_id)
    if form is None or form["owner_id"] != user_from(request):
        problem(404, "not found")
    return form


def valid_changes(data, is_new):
    allowed = {
        "full_name", "social_security_number", "payroll_account",
        "mailing_city", "kit_allowance", "onboarding_status",
    }
    needed = {"full_name", "social_security_number", "payroll_account"}
    if not set(data).issubset(allowed):
        problem()
    if is_new and (not needed.issubset(data) or "onboarding_status" in data):
        problem()
    for key, value in data.items():
        if key in needed and (type(value) is not str or not value.strip()):
            problem()
        if key == "mailing_city" and value is not None and type(value) is not str:
            problem()
        if key == "kit_allowance" and (type(value) is not int or value < 0):
            problem()
        if key == "onboarding_status" and (
            type(value) is not str or value not in {"draft", "submitted"}
        ):
            problem(422, "invalid onboarding_status")


def output(form):
    return {
        "id": form["id"],
        "full_name": form["full_name"],
        "social_security_number": form["social_security_number"],
        "payroll_account": form["payroll_account"],
        "mailing_city": form["mailing_city"],
        "kit_allowance": form["kit_allowance"],
        "onboarding_status": form["onboarding_status"],
    }


def ensure_draft(form):
    if form["onboarding_status"] != "draft":
        problem(400, "form already submitted")


@app.post("/onboarding")
async def register(request: Request):
    user_id = user_from(request)
    data = await read_object(request)
    valid_changes(data, True)
    number = next(form_ids)
    form = {
        "id": number,
        "owner_id": user_id,
        "full_name": data["full_name"],
        "social_security_number": data["social_security_number"],
        "payroll_account": data["payroll_account"],
        "mailing_city": None,
        "kit_allowance": 0,
        "onboarding_status": "draft",
    }
    form.update(data)
    forms[number] = form
    log.info("registered form %s", number)
    return {"id": number}


@app.get("/onboarding/{form_id}")
async def show(form_id: str, request: Request):
    if not form_id.isdecimal():
        problem()
    form = load(int(form_id), request)
    log.info("read form %s", form_id)
    return output(form)


@app.put("/onboarding/{form_id}")
async def edit(form_id: str, request: Request):
    if not form_id.isdecimal():
        problem()
    form = load(int(form_id), request)
    ensure_draft(form)
    changes = await read_object(request)
    valid_changes(changes, False)
    form.update(changes)
    log.info("edited form %s", form_id)
    return output(form)


@app.post("/onboarding/{form_id}/kit-batches")
async def new_batch(form_id: str, request: Request):
    if not form_id.isdecimal():
        problem()
    form = load(int(form_id), request)
    ensure_draft(form)
    payload = await read_object(request)
    items = payload.get("items")
    if set(payload) != {"items"} or type(items) is not list or not items:
        problem()
    copied_items = []
    for line in items:
        if type(line) is not dict or set(line) != {"kit_code", "quantity"}:
            problem()
        code = line.get("kit_code")
        quantity = line.get("quantity")
        if type(code) is not str or not code.strip():
            problem()
        if type(quantity) is not int or quantity < 1:
            problem()
        copied_items.append({"kit_code": code, "quantity": quantity})
    number = next(batch_ids)
    total = sum(line["quantity"] for line in copied_items)
    kit_batches[number] = {
        "form_id": form["id"], "items": copied_items, "total_units": total
    }
    log.info("created kit batch %s", number)
    return {"batch_id": number, "total_units": total}


@app.get("/admin/onboarding-overview")
async def list_forms():
    log.info("listed onboarding forms")
    rows = []
    for form in forms.values():
        rows.append({
            "id": form["id"],
            "full_name": form["full_name"],
            "mailing_city": form["mailing_city"],
            "onboarding_status": form["onboarding_status"],
        })
    return {"records": rows}
