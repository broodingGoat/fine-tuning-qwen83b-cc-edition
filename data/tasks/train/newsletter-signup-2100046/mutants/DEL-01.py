import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
deleted_records = {}
next_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def owned(sid, user):
    row = records.get(sid)
    return row if row is not None and row["owner"] == user else None


def visible(row):
    return {key: row[key] for key in ("id", "email", "name", "interests", "cadence", "status")}


def summary(row):
    return {key: row[key] for key in ("id", "name", "interests", "cadence", "status")}


async def payload(request, keys):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    for key in keys:
        value = data.get(key)
        if key == "interests":
            if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
                return None
        elif not isinstance(value, str):
            return None
    return data


@app.post("/subscriptions")
async def create(request: Request, x_user_id: str = Header(...)):
    global next_id
    data = await payload(request, ("email", "name", "interests", "cadence"))
    if data is None:
        return error(422, "Invalid subscription input")
    if data["cadence"] not in ("daily", "weekly"):
        return error(400, "cadence must be one of: daily, weekly")
    sid = next_id
    next_id += 1
    records[sid] = {"id": sid, "owner": x_user_id, "email": data["email"],
                    "name": data["name"], "interests": list(data["interests"]),
                    "cadence": data["cadence"], "status": "active"}
    log.info("subscription created id=%s", sid)
    return JSONResponse(status_code=201, content={"id": sid})


@app.get("/subscriptions")
def mine(x_user_id: str = Header(...)):
    return {"subscriptions": [summary(r) for r in records.values()
                              if r["owner"] == x_user_id]}


@app.get("/subscriptions/{sid}")
def detail(sid: int, x_user_id: str = Header(...)):
    row = owned(sid, x_user_id)
    return visible(row) if row is not None else error(404, "Subscription not found")


@app.patch("/subscriptions/{sid}")
async def edit(sid: int, request: Request, x_user_id: str = Header(...)):
    row = owned(sid, x_user_id)
    if row is None:
        return error(404, "Subscription not found")
    data = await payload(request, ("name", "interests", "cadence"))
    if data is None:
        return error(422, "Invalid subscription input")
    if data["cadence"] not in ("daily", "weekly"):
        return error(400, "cadence must be one of: daily, weekly")
    if row["status"] == "paused":
        return error(400, "Cannot edit a paused subscription")
    row.update(name=data["name"], interests=list(data["interests"]), cadence=data["cadence"])
    log.info("subscription edited id=%s", sid)
    return summary(row)


@app.post("/subscriptions/{sid}/pause")
def pause(sid: int, x_user_id: str = Header(...)):
    row = owned(sid, x_user_id)
    if row is None:
        return error(404, "Subscription not found")
    row["status"] = "paused"
    log.info("subscription paused id=%s", sid)
    return {"id": sid, "status": "paused"}


@app.delete("/subscriptions/{sid}")
def delete(sid: int, x_user_id: str = Header(...)):
    if owned(sid, x_user_id) is None:
        return error(404, "Subscription not found")
    deleted_records[sid] = records.pop(sid)
    log.info("subscription deleted id=%s", sid)
    return {"deleted": True}


@app.get("/admin/subscriptions")
def staff_list():
    return {"subscriptions": [visible(r) for r in
                              list(records.values()) + list(deleted_records.values())]}
