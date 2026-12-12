import csv
import io
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
REQUIRED = {
    "full_name", "work_email", "mobile_phone", "tax_identifier",
    "payroll_account_number", "home_address", "city", "onboarding_stage",
}


class Memory:
    def __init__(self):
        self.next_id = 1
        self.people = {}
        self.referral_rows = {}
        self.export_rows = {}
        self.paid = {}

    def for_user(self, user):
        for identifier, person in self.people.items():
            if person["owner"] == user:
                return identifier, person
        return None, None


def reset():
    app.state.db = Memory()


app.state.reset = reset
reset()


def error(code, text):
    return JSONResponse(status_code=code, content={"error": text})


async def read_json(request):
    try:
        obj = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return obj if isinstance(obj, dict) else None


def select(row, *names):
    return {name: row[name] for name in names}


@app.post("/me/profile")
async def create(request: Request, x_user_id: str | None = Header(None)):
    body = await read_json(request)
    if body is None or not REQUIRED.issubset(body) or any(
        not isinstance(body[name], str) for name in REQUIRED
    ):
        return error(400, "Invalid profile")
    if body["onboarding_stage"] not in {"pending", "complete"}:
        return error(400, "onboarding_stage must be one of: pending, complete")
    db = app.state.db
    if db.for_user(x_user_id)[1] is not None:
        return error(409, "Profile already exists")
    identifier = db.next_id
    db.next_id += 1
    db.people[identifier] = {
        **{name: body[name] for name in REQUIRED},
        "id": identifier, "owner": x_user_id, "total_paid": 0,
    }
    db.referral_rows[identifier] = select(
        db.people[identifier], "id", "full_name", "city",
        "work_email", "mobile_phone"
    )
    db.export_rows[identifier] = select(
        db.people[identifier], "id", "full_name", "city",
        "home_address", "total_paid"
    )
    db.paid[identifier] = 0
    logger.info("created profile %s", identifier)
    return {"id": identifier}


@app.get("/me/profile")
def view(x_user_id: str | None = Header(None)):
    _, person = app.state.db.for_user(x_user_id)
    if person is None:
        return error(404, "Profile not found")
    return select(
        person, "id", "full_name", "city", "onboarding_stage", "total_paid"
    )


@app.post("/me/payments")
async def add_payment(request: Request, x_user_id: str | None = Header(None)):
    body = await read_json(request)
    if body is None or type(body.get("amount")) is not int:
        return error(400, "Invalid amount")
    db = app.state.db
    identifier, person = db.for_user(x_user_id)
    if person is None:
        return error(404, "Profile not found")
    if person["onboarding_stage"] != "complete":
        return error(409, "Onboarding is not complete")
    db.paid[identifier] += body["amount"]
    person["total_paid"] = db.paid[identifier]
    db.export_rows[identifier]["total_paid"] = db.paid[identifier]
    logger.info("recorded payment for %s", identifier)
    return select(person, "id", "total_paid")


@app.post("/me/close-account")
def close(x_user_id: str | None = Header(None)):
    db = app.state.db
    identifier, person = db.for_user(x_user_id)
    if person is None:
        return error(404, "Profile not found")
    db.people.pop(identifier)
    db.referral_rows.pop(identifier, None)
    db.export_rows.pop(identifier, None)
    logger.info("closed account %s", identifier)
    return {"id": identifier, "status": "deleted"}


@app.get("/admin/profiles/search")
def find(city: str | None = None):
    matches = (
        select(person, "id", "full_name", "city")
        for person in app.state.db.people.values()
        if city is None or person["city"] == city
    )
    return {"profiles": list(matches)}


@app.get("/admin/profiles/export")
def csv_export():
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer, fieldnames=["id", "full_name", "city", "total_paid"],
        lineterminator="\n",
    )
    writer.writeheader()
    for entry in app.state.db.export_rows.values():
        writer.writerow(select(entry, "id", "full_name", "city", "total_paid"))
    return {"csv": buffer.getvalue()}


@app.get("/admin/profiles/{profile_id}")
def admin_view(profile_id: int):
    person = app.state.db.people.get(profile_id)
    if person is None:
        return error(404, "Profile not found")
    return select(person, "id", "full_name", "city", "total_paid")


@app.get("/admin/referrals")
def list_referrals():
    return {"referrals": [
        select(entry, "id", "full_name", "city")
        for entry in app.state.db.referral_rows.values()
    ]}


@app.get("/admin/payments/totals")
def payment_totals():
    return {"totals": [
        {"id": identifier, "total_paid": total}
        for identifier, total in app.state.db.paid.items()
    ]}
