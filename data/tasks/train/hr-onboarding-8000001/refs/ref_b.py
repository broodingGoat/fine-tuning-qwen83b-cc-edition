import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


app = FastAPI()
logger = logging.getLogger("app")

forms_by_user = {}
forms_by_id = {}
queue_rows = []
export_rows = []
sequence = 0
cumulative_paid = 0

strings = {
    "full_name", "work_email", "mobile_phone", "birth_date",
    "social_security_number", "direct_deposit_account", "mailing_address",
    "mailing_city", "onboarding_notes", "onboarding_stage",
}


def fail(code, message):
    return JSONResponse({"detail": message}, status_code=code)


async def read_json(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def summary(form):
    return {
        "id": form["id"],
        "full_name": form["full_name"],
        "mailing_city": form["mailing_city"],
        "onboarding_stage": form["onboarding_stage"],
        "total_amount_paid": form["total_amount_paid"],
    }


def queue_view(form):
    return {
        "id": form["id"],
        "full_name": form["full_name"],
        "mailing_city": form["mailing_city"],
    }


def payroll_view(form):
    return {
        "id": form["id"],
        "full_name": form["full_name"],
        "work_email": form["work_email"],
        "direct_deposit_account": form["direct_deposit_account"],
        "total_amount_paid": form["total_amount_paid"],
    }


@app.post("/me/intake")
async def start_intake(request: Request):
    global sequence, cumulative_paid
    owner = request.headers.get("X-User-Id")
    if not owner:
        return fail(400, "X-User-Id is required")
    data = await read_json(request)
    if data is None or any(type(data.get(key)) is not str for key in strings):
        return fail(400, "Invalid or missing field")
    amount = data.get("total_amount_paid")
    if type(amount) is not int or amount < 0:
        return fail(400, "Invalid or missing amount")
    if data["onboarding_stage"] not in {"draft", "ready"}:
        return fail(400, "onboarding_stage must be one of: draft, ready")
    if owner in forms_by_user:
        return fail(400, "Active intake already exists")

    sequence += 1
    number = sequence
    form = {key: data[key] for key in strings}
    form.update(id=number, total_amount_paid=amount)
    forms_by_user[owner] = number
    forms_by_id[number] = form
    queue_rows.append(dict(form))
    export_rows.append(dict(form))
    cumulative_paid += amount
    logger.info("intake_created id=%d", number)
    return {"id": number}


@app.get("/me/intake/{id}")
def get_intake(id: int, request: Request):
    if forms_by_user.get(request.headers.get("X-User-Id")) != id:
        return fail(404, "Intake not found")
    form = forms_by_id.get(id)
    if form is None:
        return fail(404, "Intake not found")
    return summary(form)


@app.get("/admin/waitlist")
def get_queue():
    return {"entries": [queue_view(form) for form in queue_rows]}


@app.post("/admin/intakes/search")
async def find_intakes(request: Request):
    data = await read_json(request)
    if data is None or type(data.get("full_name")) is not str:
        return fail(400, "Invalid or missing full_name")
    return {
        "entries": [
            queue_view(form) for form in forms_by_id.values()
            if form["full_name"] == data["full_name"]
        ]
    }


@app.get("/admin/monthly-export")
def get_export():
    return {"entries": [payroll_view(form) for form in export_rows]}


@app.get("/admin/paid-totals")
def get_paid_total():
    return {"total_amount_paid": cumulative_paid}


@app.post("/me/close-account")
def close_account(request: Request):
    owner = request.headers.get("X-User-Id")
    number = forms_by_user.get(owner)
    if number is None:
        return fail(404, "Intake not found")
    form = forms_by_id[number]
    if form["onboarding_stage"] != "ready":
        return fail(400, "Intake is not ready")
    del forms_by_user[owner]
    del forms_by_id[number]
    queue_rows[:] = [item for item in queue_rows if item["id"] != number]
    export_rows[:] = [item for item in export_rows if item["id"] != number]
    logger.info("account_closed id=%d", number)
    return {"id": number, "status": "deleted"}
