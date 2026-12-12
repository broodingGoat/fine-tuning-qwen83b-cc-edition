import logging
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
FIELDS = (
    "full_name", "work_email", "mobile_phone", "birth_date",
    "national_id_number", "payroll_iban", "street_address", "city",
    "onboarding_stage",
)


def reset():
    app.state.rows = {}
    app.state.owners = {}
    app.state.mailing = {}
    app.state.index = {}
    app.state.next_id = 1


app.state.reset = reset
reset()


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def identity(request):
    value = request.headers.get("X-User-Id")
    return value if value and value.strip() else None


def summary(record):
    return {
        "id": record["id"],
        "full_name": record["full_name"],
        "city": record["city"],
        "onboarding_stage": record["onboarding_stage"],
    }


@app.post("/onboarding")
async def onboarding(request: Request):
    owner = identity(request)
    if owner is None:
        return error(400, "X-User-Id required")
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        return error(400, "invalid input")
    if not isinstance(data, dict) or any(
        field not in data or not isinstance(data[field], str) or not data[field].strip()
        for field in FIELDS
    ):
        return error(400, "invalid input")
    if data["onboarding_stage"] not in ("draft", "ready"):
        return error(400, "onboarding_stage must be one of: draft, ready")
    if owner in app.state.owners:
        return error(400, "account unavailable")
    record_id = app.state.next_id
    app.state.next_id += 1
    row = {field: data[field] for field in FIELDS}
    row["id"] = record_id
    app.state.rows[record_id] = row
    app.state.owners[owner] = record_id
    app.state.mailing[record_id] = {
        "id": record_id, "full_name": row["full_name"],
        "work_email": row["work_email"],
    }
    app.state.index[record_id] = {
        "id": record_id, "full_name": row["full_name"], "city": row["city"],
    }
    log.info("onboarding registered id=%s", record_id)
    return {"id": record_id}


@app.get("/me")
def me(request: Request):
    owner = identity(request)
    if owner is None:
        return error(400, "X-User-Id required")
    record_id = app.state.owners.get(owner)
    row = app.state.rows.get(record_id)
    if row is None:
        return error(404, "not found")
    log.info("onboarding viewed id=%s", record_id)
    # Reusing the stored row adds fields the account screen does not request.
    return dict(row)


@app.post("/me/close-account")
def close_account(request: Request):
    owner = identity(request)
    if owner is None:
        return error(400, "X-User-Id required")
    record_id = app.state.owners.get(owner)
    row = app.state.rows.get(record_id)
    if row is None:
        return error(404, "not found")
    if row["onboarding_stage"] != "ready":
        return error(400, "account is not ready")
    del app.state.rows[record_id]
    del app.state.owners[owner]
    app.state.mailing.pop(record_id, None)
    app.state.index.pop(record_id, None)
    log.info("onboarding closed id=%s", record_id)
    return {"id": record_id, "status": "deleted"}


@app.get("/admin/onboarding/{id}")
def admin_onboarding(id: str):
    try:
        record_id = int(id)
    except ValueError:
        return error(404, "not found")
    row = app.state.rows.get(record_id)
    if row is None:
        return error(404, "not found")
    log.info("admin onboarding viewed id=%s", record_id)
    return summary(row)


@app.get("/admin/mailing-list")
def mailing_list():
    log.info("admin mailing list viewed")
    return {"entries": list(app.state.mailing.values())}


@app.get("/admin/search")
def search(city: str | None = None):
    if city is None:
        return error(400, "city required")
    log.info("admin search performed")
    return {
        "entries": [
            entry for entry in app.state.index.values()
            if entry["city"] == city
        ]
    }


@app.get("/admin/export")
def export():
    log.info("admin export generated")
    return {
        "entries": [
            {"id": row["id"], "full_name": row["full_name"], "city": row["city"]}
            for row in app.state.rows.values()
        ]
    }
