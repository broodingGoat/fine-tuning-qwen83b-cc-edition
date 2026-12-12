from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
rooms = {}
next_room_id = 1
next_interval_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def payload(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def integer(value):
    return type(value) is int


@app.post("/rooms")
async def create_room(request: Request):
    global next_room_id
    data = await payload(request)
    if data is None or not integer(data.get("number")) or data["number"] <= 0:
        return error(400, "invalid number")
    if any(r["number"] == data["number"] for r in rooms.values()):
        return error(409, "room number already exists")
    rid = next_room_id
    next_room_id += 1
    rooms[rid] = {"number": data["number"], "intervals": {}}
    return {"id": rid}


@app.post("/rooms/{room_id}/intervals")
async def create_interval(room_id: int, request: Request):
    global next_interval_id
    if room_id not in rooms:
        return error(404, "room not found")
    data = await payload(request)
    if data is None or any(key not in data for key in ("start", "end", "kind")):
        return error(400, "missing fields")
    start, end, kind = data["start"], data["end"], data["kind"]
    if not integer(start) or not integer(end) or not isinstance(kind, str):
        return error(400, "invalid field type")
    if kind not in ("meeting", "blocked"):
        return error(422, "invalid kind")
    if not 0 <= start < end <= 1440:
        return error(400, "invalid time bounds")
    entries = rooms[room_id]["intervals"]
    if any(start < item["end"] and item["start"] < end for item in entries.values()):
        return error(409, "interval overlaps")
    iid = next_interval_id
    next_interval_id += 1
    entries[iid] = {"id": iid, "start": start, "end": end, "kind": kind}
    return {"id": iid}


@app.get("/rooms/{room_id}/intervals")
def list_intervals(room_id: int):
    if room_id not in rooms:
        return error(404, "room not found")
    entries = rooms[room_id]["intervals"].values()
    return {"intervals": sorted(entries, key=lambda item: (item["start"], item["id"]))}


@app.delete("/rooms/{room_id}/intervals/{interval_id}")
def delete_interval(room_id: int, interval_id: int):
    if room_id not in rooms:
        return error(404, "room not found")
    entries = rooms[room_id]["intervals"]
    if interval_id not in entries:
        return error(404, "interval not found")
    del entries[interval_id]
    return {"id": interval_id, "status": "deleted"}
