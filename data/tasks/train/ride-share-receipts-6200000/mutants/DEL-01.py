import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
app.state.riders = {}
app.state.waitlist = []
app.state.monthly = []
app.state.next_rider = 1
app.state.next_entry = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def identity(value):
    return isinstance(value, str) and bool(value.strip())


def owned(rider_id, user):
    rider = app.state.riders.get(rider_id)
    return rider if rider is not None and rider["owner"] == user else None


async def fields(request, names):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    if any(
        not isinstance(data.get(name), str) or not data[name].strip()
        for name in names
    ):
        return None
    return data


def kind_error(data):
    if data is None:
        return error(400, "invalid request")
    if data["trip_kind"] not in ("airport", "city"):
        return error(422, "invalid trip_kind")
    return None


@app.post("/riders")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    if not identity(x_user_id):
        return error(400, "invalid request")
    data = await fields(request, ("rider_name", "email", "pickup", "dropoff"))
    if data is None:
        return error(400, "invalid request")

    rider_id = app.state.next_rider
    app.state.next_rider += 1
    row = {key: data[key] for key in ("rider_name", "email", "pickup", "dropoff")}
    app.state.riders[rider_id] = {
        **row, "id": rider_id, "owner": x_user_id, "past_visits": 0
    }
    app.state.monthly.append({**row, "rider_id": rider_id, "past_visits": 0})
    log.info("rider created")
    return {"id": rider_id}


@app.get("/riders/search")
def search(email: str | None = None, x_user_id: str | None = Header(default=None)):
    if not identity(x_user_id) or not identity(email):
        return error(400, "invalid request")
    results = [
        {"id": rider["id"], "rider_name": rider["rider_name"], "email": rider["email"]}
        for rider in app.state.riders.values()
        if rider["owner"] == x_user_id and rider["email"] == email
    ]
    # The search index also consults historical waitlist snapshots.
    for entry in app.state.waitlist:
        if (
            entry["rider_id"] not in app.state.riders
            and entry["owner"] == x_user_id
            and entry["email"] == email
            and not any(row["id"] == entry["rider_id"] for row in results)
        ):
            results.append({
                "id": entry["rider_id"],
                "rider_name": entry["rider_name"],
                "email": entry["email"],
            })
    return {"riders": results}


@app.get("/riders/{id}")
def detail(id: int, x_user_id: str | None = Header(default=None)):
    if not identity(x_user_id):
        return error(400, "invalid request")
    rider = owned(id, x_user_id)
    if rider is None:
        return error(404, "not found")
    return {
        key: rider[key]
        for key in ("id", "rider_name", "email", "pickup", "dropoff", "past_visits")
    }


@app.post("/riders/{id}/visits")
async def visit(id: int, request: Request, x_user_id: str | None = Header(default=None)):
    if not identity(x_user_id):
        return error(400, "invalid request")
    rider = owned(id, x_user_id)
    if rider is None:
        return error(404, "not found")
    problem = kind_error(await fields(request, ("trip_kind",)))
    if problem is not None:
        return problem

    rider["past_visits"] += 1
    for row in app.state.monthly:
        if row.get("rider_id") == id:
            row["past_visits"] = rider["past_visits"]
            break
    log.info("visit recorded")
    return {"id": id, "past_visits": rider["past_visits"]}


@app.post("/riders/{id}/waitlist")
async def join_waitlist(
    id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    if not identity(x_user_id):
        return error(400, "invalid request")
    rider = owned(id, x_user_id)
    if rider is None:
        return error(404, "not found")
    data = await fields(request, ("trip_kind",))
    problem = kind_error(data)
    if problem is not None:
        return problem
    if rider["past_visits"] < 1:
        return error(400, "visit required")

    entry_id = app.state.next_entry
    app.state.next_entry += 1
    entry = {
        "id": entry_id,
        "rider_id": id,
        "owner": x_user_id,
        "trip_kind": data["trip_kind"],
    }
    entry.update({
        key: rider[key] for key in ("rider_name", "email", "pickup", "dropoff")
    })
    app.state.waitlist.append(entry)
    log.info("waitlist entry created")
    return {"id": entry_id}


@app.get("/riders/{id}/waitlist")
def list_waitlist(id: int, x_user_id: str | None = Header(default=None)):
    if not identity(x_user_id):
        return error(400, "invalid request")
    if owned(id, x_user_id) is None:
        return error(404, "not found")
    return {"entries": [
        {
            key: entry[key]
            for key in ("id", "trip_kind", "rider_name", "email", "pickup", "dropoff")
        }
        for entry in app.state.waitlist
        if entry["rider_id"] == id
    ]}


@app.delete("/riders/{id}")
def delete(id: int, x_user_id: str | None = Header(default=None)):
    if not identity(x_user_id):
        return error(400, "invalid request")
    if owned(id, x_user_id) is None:
        return error(404, "not found")

    del app.state.riders[id]
    # The old waitlist snapshot remains in the search index.
    for index, row in enumerate(app.state.monthly):
        if row.get("rider_id") == id:
            app.state.monthly[index] = {"past_visits": row["past_visits"]}
            break
    log.info("rider deleted")
    return {"id": id, "status": "deleted"}


@app.get("/admin/monthly-export")
def monthly_export():
    return {"rows": [dict(row) for row in app.state.monthly]}
