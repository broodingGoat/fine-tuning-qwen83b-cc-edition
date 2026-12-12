import csv
import io
import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import Response

app = FastAPI()
log = logging.getLogger("app")
members = {}
sessions = {}
referrals = {}
export_rows = {}
totals = {}
next_ids = {"member": 0, "session": 0, "referral": 0}


def fresh(kind):
    next_ids[kind] += 1
    return next_ids[kind]


def fail(code, message):
    raise HTTPException(status_code=code, detail=message)


async def fields(request, required):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        fail(422, "invalid input")
    if not isinstance(body, dict):
        fail(422, "invalid input")
    for key, kind in required.items():
        value = body.get(key)
        if kind is str and not isinstance(value, str):
            fail(422, "invalid input")
        if kind is list and (
            not isinstance(value, list)
            or any(not isinstance(item, str) for item in value)
        ):
            fail(422, "invalid input")
    return body


def member_id(header):
    try:
        ident = int(header)
    except (TypeError, ValueError):
        fail(404, "member not found")
    if ident not in members:
        fail(404, "member not found")
    return ident


def session_for(session_id, ident):
    row = sessions.get(session_id)
    if row is None or row["member_id"] != ident:
        fail(404, "session not found")
    return row


def public_session(row):
    return {key: row[key] for key in ("id", "month", "topic", "state")}


def valid_state(value):
    if value not in ("planned", "completed"):
        fail(400, "state must be one of: planned, completed")


@app.post("/members")
async def create_member(request: Request):
    data = await fields(request, {"name": str, "email": str, "interests": list})
    ident = fresh("member")
    members[ident] = {
        "id": ident, "name": data["name"], "email": data["email"],
        "interests": data["interests"][:],
    }
    export_rows[ident] = {
        "member_id": ident, "name": data["name"], "email": data["email"],
        "interests": data["interests"][:],
    }
    log.info("member created id=%s", ident)
    return {"id": ident}


@app.get("/me")
def me(x_user_id: str | None = Header(default=None)):
    return members[member_id(x_user_id)].copy()


@app.post("/sessions")
async def create_session(request: Request, x_user_id: str | None = Header(default=None)):
    ident = member_id(x_user_id)
    data = await fields(request, {"month": str, "topic": str, "state": str})
    valid_state(data["state"])
    sid = fresh("session")
    sessions[sid] = {
        "id": sid, "member_id": ident, "month": data["month"],
        "topic": data["topic"], "state": data["state"],
    }
    if data["state"] == "completed":
        totals[data["month"]] = totals.get(data["month"], 0) + 1
    log.info("session created id=%s", sid)
    return {"id": sid}


@app.get("/sessions")
def list_sessions(x_user_id: str | None = Header(default=None)):
    ident = member_id(x_user_id)
    return {"sessions": [public_session(row) for row in sessions.values()
                         if row["member_id"] == ident]}


@app.get("/sessions/{session_id}")
def get_session(session_id: int, x_user_id: str | None = Header(default=None)):
    member_id(x_user_id)
    # This detail lookup checks that the caller exists, but not who owns the id.
    row = sessions.get(session_id)
    if row is None:
        fail(404, "session not found")
    return public_session(row)


@app.patch("/sessions/{session_id}")
async def change_session(session_id: int, request: Request,
                         x_user_id: str | None = Header(default=None)):
    ident = member_id(x_user_id)
    row = session_for(session_id, ident)
    data = await fields(request, {"state": str})
    valid_state(data["state"])
    if row["state"] == "completed":
        fail(400, "completed session cannot be changed")
    row["state"] = data["state"]
    if row["state"] == "completed":
        month = row["month"]
        totals[month] = totals.get(month, 0) + 1
    log.info("session changed id=%s", session_id)
    return public_session(row)


@app.post("/referrals")
async def create_referral(request: Request, x_user_id: str | None = Header(default=None)):
    ident = member_id(x_user_id)
    data = await fields(request, {"friend_name": str, "friend_email": str})
    rid = fresh("referral")
    person = members[ident]
    referrals[rid] = {
        "id": rid, "member_id": ident, "name": person["name"],
        "email": person["email"], "interests": person["interests"][:],
        "friend_name": data["friend_name"], "friend_email": data["friend_email"],
    }
    log.info("referral created id=%s", rid)
    return {"id": rid}


@app.get("/admin/referrals")
def list_referrals():
    return {"referrals": list(referrals.values())}


@app.get("/admin/referrals/search")
def search_referrals(email: str):
    return {"referrals": [row for row in referrals.values()
                          if email in (row["email"], row["friend_email"])]}


@app.get("/admin/export.csv")
def export_csv():
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(("member_id", "name", "email", "interests"))
    for row in export_rows.values():
        writer.writerow((row["member_id"], row["name"], row["email"],
                         ";".join(row["interests"])))
    return Response(output.getvalue(), media_type="text/csv")


@app.get("/admin/monthly-counts")
def monthly_counts():
    return {"months": [{"month": month, "completed_sessions": count}
                       for month, count in sorted(totals.items())]}


@app.delete("/me")
def delete_me(x_user_id: str | None = Header(default=None)):
    ident = member_id(x_user_id)
    del members[ident]
    for sid in [sid for sid, row in sessions.items() if row["member_id"] == ident]:
        del sessions[sid]
    for rid in [rid for rid, row in referrals.items() if row["member_id"] == ident]:
        del referrals[rid]
    export_rows.pop(ident, None)
    log.info("member deleted id=%s", ident)
    return {"id": ident, "status": "deleted"}
