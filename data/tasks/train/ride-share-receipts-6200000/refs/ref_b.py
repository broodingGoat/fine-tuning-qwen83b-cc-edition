import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
app.state.riders = {}
app.state.waitlist = []
app.state.monthly = []
app.state.next_rider = 1
app.state.next_entry = 1

DETAIL = ("rider_name", "email", "pickup", "dropoff")
KINDS = {"airport", "city"}


class BadInput(Exception):
    pass


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


def require_user(user):
    if not isinstance(user, str) or not user.strip():
        raise BadInput()


def find(rider_id, user):
    row = app.state.riders.get(rider_id)
    if row is None or row["owner"] != user:
        return None
    return row


async def read_strings(request, keys):
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise BadInput()
        for key in keys:
            if not isinstance(payload.get(key), str) or not payload[key].strip():
                raise BadInput()
        return payload
    except (ValueError, UnicodeDecodeError, BadInput):
        raise BadInput()


def before(rider_id, user):
    try:
        require_user(user)
    except BadInput:
        return None, fail(400, "invalid request")
    row = find(rider_id, user)
    if row is None:
        return None, fail(404, "not found")
    return row, None


def public_row(row):
    return {
        "id": row["id"],
        **{key: row[key] for key in DETAIL},
        "past_visits": row["past_visits"],
    }


@app.post("/riders")
async def create(request: Request, x_user_id: str | None = Header(None)):
    try:
        require_user(x_user_id)
        values = await read_strings(request, DETAIL)
    except BadInput:
        return fail(400, "invalid request")

    number = app.state.next_rider
    app.state.next_rider = number + 1
    profile = {"id": number, "owner": x_user_id, "past_visits": 0}
    profile.update({key: values[key] for key in DETAIL})
    app.state.riders[number] = profile
    app.state.monthly.append({
        "rider_id": number,
        **{key: profile[key] for key in DETAIL},
        "past_visits": 0,
    })
    logger.info("registered rider")
    return {"id": number}


@app.get("/riders/search")
def search(email: str | None = None, x_user_id: str | None = Header(None)):
    try:
        require_user(x_user_id)
        if not isinstance(email, str) or not email.strip():
            raise BadInput()
    except BadInput:
        return fail(400, "invalid request")
    return {"riders": [
        {"id": row["id"], "rider_name": row["rider_name"], "email": row["email"]}
        for row in app.state.riders.values()
        if row["owner"] == x_user_id and row["email"] == email
    ]}


@app.get("/riders/{id}")
def get_rider(id: int, x_user_id: str | None = Header(None)):
    row, problem = before(id, x_user_id)
    return problem if problem is not None else public_row(row)


@app.post("/riders/{id}/visits")
async def record_visit(
    id: int, request: Request, x_user_id: str | None = Header(None)
):
    row, problem = before(id, x_user_id)
    if problem is not None:
        return problem
    try:
        data = await read_strings(request, ("trip_kind",))
    except BadInput:
        return fail(400, "invalid request")
    if data["trip_kind"] not in KINDS:
        return fail(422, "invalid trip_kind")

    row["past_visits"] += 1
    for export_row in app.state.monthly:
        if export_row.get("rider_id") == id:
            export_row["past_visits"] = row["past_visits"]
    logger.info("completed trip recorded")
    return {"id": id, "past_visits": row["past_visits"]}


@app.post("/riders/{id}/waitlist")
async def add_waitlist(
    id: int, request: Request, x_user_id: str | None = Header(None)
):
    row, problem = before(id, x_user_id)
    if problem is not None:
        return problem
    try:
        data = await read_strings(request, ("trip_kind",))
    except BadInput:
        return fail(400, "invalid request")
    if data["trip_kind"] not in KINDS:
        return fail(422, "invalid trip_kind")
    if row["past_visits"] == 0:
        return fail(400, "visit required")

    number = app.state.next_entry
    app.state.next_entry = number + 1
    app.state.waitlist.append({
        "id": number,
        "rider_id": id,
        "trip_kind": data["trip_kind"],
        **{key: row[key] for key in DETAIL},
    })
    logger.info("joined waitlist")
    return {"id": number}


@app.get("/riders/{id}/waitlist")
def get_waitlist(id: int, x_user_id: str | None = Header(None)):
    row, problem = before(id, x_user_id)
    if problem is not None:
        return problem
    return {"entries": [
        {
            "id": entry["id"],
            "trip_kind": entry["trip_kind"],
            **{key: entry[key] for key in DETAIL},
        }
        for entry in app.state.waitlist
        if entry["rider_id"] == id
    ]}


@app.delete("/riders/{id}")
def delete_rider(id: int, x_user_id: str | None = Header(None)):
    row, problem = before(id, x_user_id)
    if problem is not None:
        return problem

    app.state.riders.pop(id)
    app.state.waitlist[:] = [
        entry for entry in app.state.waitlist if entry["rider_id"] != id
    ]
    app.state.monthly[:] = [
        {"past_visits": export_row["past_visits"]}
        if export_row.get("rider_id") == id else export_row
        for export_row in app.state.monthly
    ]
    logger.info("account deleted")
    return {"id": id, "status": "deleted"}


@app.get("/admin/monthly-export")
def export_month():
    return {"rows": [row.copy() for row in app.state.monthly]}
