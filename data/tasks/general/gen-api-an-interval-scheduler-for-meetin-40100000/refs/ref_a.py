from fastapi import Body, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


app = FastAPI()
rooms = {}
reservations = {}
next_room_id = 1
next_reservation_id = 1


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


def fail(status, message):
    raise HTTPException(status_code=status, detail=message)


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


def fields(data, required):
    if any(key not in data or type(data[key]) is not kind for key, kind in required.items()):
        fail(422, "invalid input")


@app.post("/rooms")
def create_room(data: dict = Body(...)):
    global next_room_id
    fields(data, {"code": str, "size": str})
    code = data["code"].strip()
    if data["size"] not in ("small", "large"):
        fail(422, "invalid size")
    if not code:
        fail(422, "invalid code")
    if any(existing["code"] == code for existing in rooms.values()):
        fail(409, "duplicate code")
    identifier = next_room_id
    next_room_id += 1
    rooms[identifier] = {"id": identifier, "code": code, "size": data["size"]}
    return {"id": identifier}


@app.get("/rooms")
def list_rooms():
    return {"rooms": [rooms[key] for key in sorted(rooms)]}


@app.post("/reservations")
def create_reservation(data: dict = Body(...)):
    global next_reservation_id
    fields(data, {"room_id": int, "start": int, "end": int})
    room_id, start, end = data["room_id"], data["start"], data["end"]
    if not 0 <= start < end <= 1440:
        fail(422, "invalid interval")
    if room_id not in rooms:
        fail(404, "not found")
    for item in reservations.values():
        if item["room_id"] == room_id and start < item["end"] and item["start"] < end:
            fail(409, "overlap")
    identifier = next_reservation_id
    next_reservation_id += 1
    reservations[identifier] = {
        "id": identifier, "room_id": room_id, "start": start, "end": end
    }
    return {"id": identifier}


@app.get("/rooms/{room_id}/reservations")
def list_reservations(room_id: int):
    if room_id not in rooms:
        fail(404, "not found")
    items = (item for item in reservations.values() if item["room_id"] == room_id)
    return {"reservations": sorted(items, key=lambda item: (item["start"], item["id"]))}


@app.delete("/reservations/{reservation_id}", status_code=204)
def delete_reservation(reservation_id: int):
    if reservation_id not in reservations:
        fail(404, "not found")
    del reservations[reservation_id]
