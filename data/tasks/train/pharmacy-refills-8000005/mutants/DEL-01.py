import csv
import io
import logging
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
log = logging.getLogger("app")
members = {}
referrals = {}
export_rows = {}
monthly = {}
next_member = 1
next_referral = 1
FIELDS = ("referral_id", "name", "dob", "email", "phone", "drug", "prescriber", "note", "status")


def error(code, message):
    return JSONResponse({"error": message}, status_code=code)


async def fields(request, names):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or any(
        key not in data or type(data[key]) is not str for key in names
    ):
        return None
    return data


def identity(request):
    value = request.headers.get("X-User-Id")
    return value if value else None


def visible(user):
    return [dict(row) for row in referrals.values() if row["owner"] == user]


def public(row):
    return {key: row[key] for key in FIELDS}


@app.post("/me")
async def create_member(request: Request):
    global next_member
    user = identity(request)
    data = await fields(request, ("name", "dob", "email", "phone"))
    if not user or data is None:
        return error(400, "invalid input")
    if user in members:
        return error(409, "account exists")
    member_id = next_member
    next_member += 1
    members[user] = {"member_id": member_id, **{k: data[k] for k in ("name", "dob", "email", "phone")}}
    log.info("member created")
    return JSONResponse({"member_id": member_id}, status_code=201)


@app.get("/me")
async def get_member(request: Request):
    member = members.get(identity(request))
    if member is None:
        return error(404, "not found")
    return member.copy()


@app.delete("/me")
async def delete_member(request: Request):
    user = identity(request)
    if user not in members:
        return error(404, "not found")
    del members[user]
    owned = [rid for rid, row in referrals.items() if row["owner"] == user]
    for rid in owned:
        del referrals[rid]
        # The prepared CSV row is mistakenly left behind.
    log.info("member deleted")
    return Response(status_code=204)


@app.post("/referrals")
async def create_referral(request: Request):
    global next_referral
    user = identity(request)
    data = await fields(request, ("drug", "prescriber", "note"))
    if data is None:
        return error(400, "invalid input")
    if user not in members:
        return error(404, "not found")
    rid = next_referral
    next_referral += 1
    member = members[user]
    row = {
        "referral_id": rid, "owner": user,
        **{key: member[key] for key in ("name", "dob", "email", "phone")},
        **{key: data[key] for key in ("drug", "prescriber", "note")},
        "status": "pending",
    }
    referrals[rid] = row
    export_rows[rid] = public(row)
    log.info("referral created")
    return JSONResponse({"referral_id": rid}, status_code=201)


@app.get("/referrals/search")
async def search_referrals(request: Request, drug: str = ""):
    user = identity(request)
    if user not in members:
        return error(404, "not found")
    return {"referrals": [public(r) for r in visible(user) if drug.lower() in r["drug"].lower()]}


@app.get("/referrals")
async def list_referrals(request: Request):
    user = identity(request)
    if user not in members:
        return error(404, "not found")
    return {"referrals": [public(r) for r in visible(user)]}


@app.get("/referrals/{referral_id}")
async def get_referral(referral_id: int, request: Request):
    row = referrals.get(referral_id)
    if row is None or row["owner"] != identity(request):
        return error(404, "not found")
    return public(row)


@app.patch("/referrals/{referral_id}")
async def change_referral(referral_id: int, request: Request):
    data = await fields(request, ("status",))
    if data is None:
        return error(400, "invalid input")
    if data["status"] not in ("pending", "completed"):
        return error(422, "invalid status")
    row = referrals.get(referral_id)
    if row is None or row["owner"] != identity(request):
        return error(404, "not found")
    if row["status"] == "completed":
        return error(409, "already completed")
    row["status"] = data["status"]
    export_rows[referral_id]["status"] = data["status"]
    if data["status"] == "completed":
        month = datetime.now(timezone.utc).strftime("%Y-%m")
        monthly[month] = monthly.get(month, 0) + 1
    log.info("referral updated")
    return {"referral_id": referral_id, "status": row["status"]}


@app.get("/admin/referrals")
async def admin_referrals():
    return {"referrals": [public(r) for r in referrals.values()]}


@app.get("/admin/export")
async def admin_export():
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(export_rows.values())
    return Response(stream.getvalue(), media_type="text/csv")


@app.get("/admin/monthly")
async def admin_monthly():
    return {"months": [
        {"month": key, "completed_sessions": monthly[key]}
        for key in sorted(monthly)
    ]}
