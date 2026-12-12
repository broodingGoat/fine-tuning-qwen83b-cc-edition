import csv
import io
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
FIELDS = (
    "full_name", "work_email", "mobile_phone", "tax_identifier",
    "payroll_account_number", "home_address", "city", "onboarding_stage",
)


def reset():
    app.state.profiles = {}
    app.state.referrals = {}
    app.state.exports = {}
    app.state.totals = {}
    app.state.next_id = 1


app.state.reset = reset
reset()


def fail(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def object_body(request):
    try:
        data = await request.json()
        return data if isinstance(data, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def owned(user):
    return next(
        (p for p in app.state.profiles.values() if p["owner"] == user), None
    )


@app.post("/me/profile")
async def register(request: Request, x_user_id: str | None = Header(default=None)):
    data = await object_body(request)
    if data is None or any(
        field not in data or not isinstance(data[field], str) for field in FIELDS
    ):
        return fail(400, "Invalid profile")
    if data["onboarding_stage"] not in ("pending", "complete"):
        return fail(400, "onboarding_stage must be one of: pending, complete")
    if owned(x_user_id):
        return fail(409, "Profile already exists")
    identifier = app.state.next_id
    app.state.next_id += 1
    profile = dict(data)
    profile.update(id=identifier, owner=x_user_id, total_paid=0)
    app.state.profiles[identifier] = profile
    app.state.referrals[identifier] = {
        "id": identifier, "full_name": data["full_name"],
        "city": data["city"], "work_email": data["work_email"],
        "mobile_phone": data["mobile_phone"],
    }
    app.state.exports[identifier] = {
        "id": identifier, "full_name": data["full_name"],
        "city": data["city"], "total_paid": 0,
        "home_address": data["home_address"],
    }
    app.state.totals[identifier] = 0
    log.info("profile created id=%s", identifier)
    return {"id": identifier}


@app.get("/me/profile")
def my_profile(x_user_id: str | None = Header(default=None)):
    p = owned(x_user_id)
    if p is None:
        return fail(404, "Profile not found")
    # Reusing the stored row exposes all of its form fields on this screen.
    return {key: value for key, value in p.items() if key != "owner"}


@app.post("/me/payments")
async def payment(request: Request, x_user_id: str | None = Header(default=None)):
    data = await object_body(request)
    if data is None or type(data.get("amount")) is not int:
        return fail(400, "Invalid amount")
    p = owned(x_user_id)
    if p is None:
        return fail(404, "Profile not found")
    if p["onboarding_stage"] != "complete":
        return fail(409, "Onboarding is not complete")
    p["total_paid"] += data["amount"]
    identifier = p["id"]
    app.state.totals[identifier] = p["total_paid"]
    app.state.exports[identifier]["total_paid"] = p["total_paid"]
    log.info("payment recorded id=%s", identifier)
    return {"id": identifier, "total_paid": p["total_paid"]}


@app.post("/me/close-account")
def close_account(x_user_id: str | None = Header(default=None)):
    p = owned(x_user_id)
    if p is None:
        return fail(404, "Profile not found")
    identifier = p["id"]
    del app.state.profiles[identifier]
    app.state.referrals.pop(identifier, None)
    app.state.exports.pop(identifier, None)
    log.info("account closed id=%s", identifier)
    return {"id": identifier, "status": "deleted"}


@app.get("/admin/profiles/search")
def search(city: str | None = None):
    return {"profiles": [
        {key: p[key] for key in ("id", "full_name", "city")}
        for p in app.state.profiles.values()
        if city is None or p["city"] == city
    ]}


@app.get("/admin/profiles/export")
def export():
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(("id", "full_name", "city", "total_paid"))
    for row in app.state.exports.values():
        writer.writerow([row[key] for key in (
            "id", "full_name", "city", "total_paid"
        )])
    return {"csv": output.getvalue()}


@app.get("/admin/profiles/{profile_id}")
def admin_profile(profile_id: int):
    p = app.state.profiles.get(profile_id)
    if p is None:
        return fail(404, "Profile not found")
    return {key: p[key] for key in (
        "id", "full_name", "city", "total_paid"
    )}


@app.get("/admin/referrals")
def referrals():
    return {"referrals": [
        {key: row[key] for key in ("id", "full_name", "city")}
        for row in app.state.referrals.values()
    ]}


@app.get("/admin/payments/totals")
def totals():
    return {"totals": [
        {"id": identifier, "total_paid": amount}
        for identifier, amount in app.state.totals.items()
    ]}
