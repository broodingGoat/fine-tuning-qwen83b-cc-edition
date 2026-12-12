import csv
from io import StringIO
import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import PlainTextResponse

app = FastAPI()
logger = logging.getLogger("app")
people = {}
meetings = {}
invites = []
spreadsheet = []
completed_by_month = {}
counters = [0, 0, 0]


def error(status, text):
    raise HTTPException(status_code=status, detail=text)


def number(slot):
    counters[slot] += 1
    return counters[slot]


async def typed(request, schema):
    try:
        obj = await request.json()
    except (ValueError, UnicodeDecodeError):
        error(422, "invalid input")
    if not isinstance(obj, dict):
        error(422, "invalid input")
    for name, expected in schema.items():
        value = obj.get(name)
        if expected == "text" and type(value) is not str:
            error(422, "invalid input")
        if expected == "interests" and (
            type(value) is not list or any(type(v) is not str for v in value)
        ):
            error(422, "invalid input")
    return obj


def caller(header):
    if header is None or not header.isdecimal():
        error(404, "member not found")
    key = int(header)
    if key not in people:
        error(404, "member not found")
    return key


def meeting(key, who):
    record = meetings.get(key)
    if record is None or record["owner"] != who:
        error(404, "session not found")
    return record


def session_result(record):
    return {
        "id": record["id"], "month": record["month"],
        "topic": record["topic"], "state": record["state"],
    }


def check_state(state):
    if state not in ("planned", "completed"):
        error(400, "state must be one of: planned, completed")


def count(month):
    completed_by_month[month] = completed_by_month.get(month, 0) + 1


@app.post("/members")
async def signup(request: Request):
    obj = await typed(request, {"name": "text", "email": "text",
                                "interests": "interests"})
    key = number(0)
    person = {"id": key, "name": obj["name"], "email": obj["email"],
              "interests": list(obj["interests"])}
    people[key] = person
    spreadsheet.append({"member_id": key, "name": person["name"],
                        "email": person["email"], "interests": list(person["interests"])})
    logger.info("signup %d", key)
    return {"id": key}


@app.get("/me")
def profile(x_user_id: str | None = Header(default=None)):
    return dict(people[caller(x_user_id)])


@app.post("/sessions")
async def schedule(request: Request, x_user_id: str | None = Header(default=None)):
    who = caller(x_user_id)
    obj = await typed(request, {"month": "text", "topic": "text", "state": "text"})
    check_state(obj["state"])
    key = number(1)
    meetings[key] = {"id": key, "owner": who, "month": obj["month"],
                     "topic": obj["topic"], "state": obj["state"]}
    if obj["state"] == "completed":
        count(obj["month"])
    logger.info("session scheduled %d", key)
    return {"id": key}


@app.get("/sessions")
def schedule_list(x_user_id: str | None = Header(default=None)):
    who = caller(x_user_id)
    return {"sessions": [session_result(value) for value in meetings.values()
                         if value["owner"] == who]}


@app.get("/sessions/{session_id}")
def schedule_detail(session_id: int, x_user_id: str | None = Header(default=None)):
    who = caller(x_user_id)
    return session_result(meeting(session_id, who))


@app.patch("/sessions/{session_id}")
async def revise(session_id: int, request: Request,
                 x_user_id: str | None = Header(default=None)):
    who = caller(x_user_id)
    record = meeting(session_id, who)
    obj = await typed(request, {"state": "text"})
    check_state(obj["state"])
    if record["state"] == "completed":
        error(400, "completed session cannot be changed")
    record["state"] = obj["state"]
    if obj["state"] == "completed":
        count(record["month"])
    logger.info("session revised %d", session_id)
    return session_result(record)


@app.post("/referrals")
async def invite(request: Request, x_user_id: str | None = Header(default=None)):
    who = caller(x_user_id)
    obj = await typed(request, {"friend_name": "text", "friend_email": "text"})
    key = number(2)
    person = people[who]
    invites.append({
        "id": key, "member_id": who, "name": person["name"],
        "email": person["email"], "interests": list(person["interests"]),
        "friend_name": obj["friend_name"], "friend_email": obj["friend_email"],
    })
    logger.info("referral %d", key)
    return {"id": key}


@app.get("/admin/referrals")
def invite_list():
    return {"referrals": list(invites)}


@app.get("/admin/referrals/search")
def invite_search(email: str):
    return {"referrals": [item for item in invites
                          if email == item["email"] or email == item["friend_email"]]}


@app.get("/admin/export.csv")
def spreadsheet_download():
    buffer = StringIO()
    table = csv.DictWriter(buffer, fieldnames=["member_id", "name", "email", "interests"])
    table.writeheader()
    for entry in spreadsheet:
        table.writerow({**entry, "interests": ";".join(entry["interests"])})
    return PlainTextResponse(buffer.getvalue(), media_type="text/csv")


@app.get("/admin/monthly-counts")
def monthly_report():
    return {"months": [{"month": month, "completed_sessions": completed_by_month[month]}
                       for month in sorted(completed_by_month)]}


@app.delete("/me")
def close_account(x_user_id: str | None = Header(default=None)):
    who = caller(x_user_id)
    people.pop(who)
    for key, value in list(meetings.items()):
        if value["owner"] == who:
            meetings.pop(key)
    invites[:] = [entry for entry in invites if entry["member_id"] != who]
    spreadsheet[:] = [entry for entry in spreadsheet if entry["member_id"] != who]
    logger.info("account closed %d", who)
    return {"id": who, "status": "deleted"}
