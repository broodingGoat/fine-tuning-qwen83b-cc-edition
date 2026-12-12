import csv
import io
import logging
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
logger = logging.getLogger("app")
COLUMNS = ("referral_id", "name", "dob", "email", "phone", "drug", "prescriber", "note", "status")


class Memory:
    def __init__(self):
        self.people = {}
        self.entries = {}
        self.csv_snapshot = {}
        self.totals = {}
        self.person_sequence = 0
        self.entry_sequence = 0

    def rows_for(self, user):
        return [entry for entry in self.entries.values() if entry["user"] == user]

    def discard(self, user):
        self.people.pop(user)
        for entry in self.rows_for(user):
            number = entry["referral_id"]
            self.entries.pop(number)
            self.csv_snapshot.pop(number, None)


store = Memory()


def failure(status, text):
    return JSONResponse(status_code=status, content={"error": text})


async def parse(request, keys):
    try:
        obj = await request.json()
        if not isinstance(obj, dict):
            return None
        for key in keys:
            if type(obj.get(key)) is not str:
                return None
        return obj
    except (ValueError, UnicodeDecodeError):
        return None


def user_from(request):
    return request.headers.get("X-User-Id") or None


def projection(entry):
    return {column: entry[column] for column in COLUMNS}


def owned_entry(number, user):
    entry = store.entries.get(number)
    if entry is None or entry["user"] != user:
        return None
    return entry


@app.post("/me")
async def register(request: Request):
    info = await parse(request, ("name", "dob", "email", "phone"))
    user = user_from(request)
    if info is None or user is None:
        return failure(400, "invalid input")
    if user in store.people:
        return failure(409, "account exists")
    store.person_sequence += 1
    store.people[user] = {
        "member_id": store.person_sequence,
        "name": info["name"],
        "dob": info["dob"],
        "email": info["email"],
        "phone": info["phone"],
    }
    logger.info("registration completed")
    return JSONResponse(status_code=201, content={"member_id": store.person_sequence})


@app.get("/me")
async def profile(request: Request):
    person = store.people.get(user_from(request))
    return dict(person) if person is not None else failure(404, "not found")


@app.delete("/me")
async def close_account(request: Request):
    user = user_from(request)
    if user not in store.people:
        return failure(404, "not found")
    store.discard(user)
    logger.info("account closed")
    return Response(status_code=204)


@app.post("/referrals")
async def submit(request: Request):
    info = await parse(request, ("drug", "prescriber", "note"))
    if info is None:
        return failure(400, "invalid input")
    user = user_from(request)
    person = store.people.get(user)
    if person is None:
        return failure(404, "not found")
    store.entry_sequence += 1
    number = store.entry_sequence
    entry = {
        "user": user,
        "referral_id": number,
        "name": person["name"],
        "dob": person["dob"],
        "email": person["email"],
        "phone": person["phone"],
        "drug": info["drug"],
        "prescriber": info["prescriber"],
        "note": info["note"],
        "status": "pending",
    }
    store.entries[number] = entry
    store.csv_snapshot[number] = projection(entry)
    logger.info("referral submitted")
    return JSONResponse(status_code=201, content={"referral_id": number})


@app.get("/referrals/search")
async def search(request: Request, drug: str = ""):
    user = user_from(request)
    if user not in store.people:
        return failure(404, "not found")
    matches = (
        projection(entry) for entry in store.rows_for(user)
        if drug.casefold() in entry["drug"].casefold()
    )
    return {"referrals": list(matches)}


@app.get("/referrals")
async def mine(request: Request):
    user = user_from(request)
    if user not in store.people:
        return failure(404, "not found")
    return {"referrals": [projection(entry) for entry in store.rows_for(user)]}


@app.get("/referrals/{referral_id}")
async def one(referral_id: int, request: Request):
    entry = owned_entry(referral_id, user_from(request))
    if entry is None:
        return failure(404, "not found")
    return projection(entry)


@app.patch("/referrals/{referral_id}")
async def revise(referral_id: int, request: Request):
    info = await parse(request, ("status",))
    if info is None:
        return failure(400, "invalid input")
    status = info["status"]
    if status not in {"pending", "completed"}:
        return failure(422, "invalid status")
    entry = owned_entry(referral_id, user_from(request))
    if entry is None:
        return failure(404, "not found")
    if entry["status"] == "completed":
        return failure(409, "already completed")
    entry["status"] = status
    store.csv_snapshot[referral_id]["status"] = status
    if status == "completed":
        month = datetime.now(timezone.utc).strftime("%Y-%m")
        store.totals[month] = store.totals.get(month, 0) + 1
    logger.info("referral status changed")
    return {"referral_id": referral_id, "status": status}


@app.get("/admin/referrals")
async def all_referrals():
    return {"referrals": [projection(entry) for entry in store.entries.values()]}


@app.get("/admin/export")
async def download():
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=COLUMNS)
    writer.writeheader()
    for row in store.csv_snapshot.values():
        writer.writerow(row)
    return Response(content=output.getvalue(), media_type="text/csv")


@app.get("/admin/monthly")
async def totals():
    return {"months": [
        {"month": month, "completed_sessions": store.totals[month]}
        for month in sorted(store.totals)
    ]}
