from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response


app = FastAPI()
room_rows = []
reservation_rows = []


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


@app.exception_handler(RequestValidationError)
async def invalid_path(request, exc):
    return error(422, "invalid input")


async def json_fields(request, schema):
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    for key, expected in schema.items():
        if key not in payload or type(payload[key]) is not expected:
            return None
    return payload


@app.post("/rooms")
async def add_room(request: Request):
    payload = await json_fields(request, {"code": str, "size": str})
    if payload is None:
        return error(422, "invalid input")
    code = payload["code"].strip()
    size = payload["size"]
    if size not in {"small", "large"}:
        return error(422, "invalid size")
    if not code:
        return error(422, "invalid code")
    if any(row["code"] == code for row in room_rows):
        return error(409, "duplicate code")
    record = {"id": len(room_rows) + 1, "code": code, "size": size}
    room_rows.append(record)
    return {"id": record["id"]}


@app.get("/rooms")
async def all_rooms():
    return {"rooms": list(room_rows)}


@app.post("/reservations")
async def reserve(request: Request):
    payload = await json_fields(request, {"room_id": int, "start": int, "end": int})
    if payload is None:
        return error(422, "invalid input")
    room_id = payload["room_id"]
    start = payload["start"]
    end = payload["end"]
    if start < 0 or start >= end or end > 1440:
        return error(422, "invalid interval")
    if not any(row["id"] == room_id for row in room_rows):
        return error(404, "not found")
    for row in reservation_rows:
        if row["room_id"] == room_id and max(start, row["start"]) < min(end, row["end"]):
            return error(409, "overlap")
    identifier = getattr(app.state, "next_reservation", 1)
    app.state.next_reservation = identifier + 1
    reservation_rows.append(
        {"id": identifier, "room_id": room_id, "start": start, "end": end}
    )
    return {"id": identifier}


@app.get("/rooms/{room_id}/reservations")
async def room_schedule(room_id: int):
    if not any(row["id"] == room_id for row in room_rows):
        return error(404, "not found")
    items = [row for row in reservation_rows if row["room_id"] == room_id]
    items.sort(key=lambda row: (row["start"], row["id"]))
    return {"reservations": items}


@app.delete("/reservations/{reservation_id}", status_code=204)
async def cancel(reservation_id: int):
    for index, row in enumerate(reservation_rows):
        if row["id"] == reservation_id:
            reservation_rows.pop(index)
            return Response(status_code=204)
    return error(404, "not found")
