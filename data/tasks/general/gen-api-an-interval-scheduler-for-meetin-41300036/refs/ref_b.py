from dataclasses import dataclass, field

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


@dataclass
class Room:
    number: int
    slots: list = field(default_factory=list)


app = FastAPI()
room_data: dict[int, Room] = {}
room_counter = 0
slot_counter = 0


def fail(code: int, text: str):
    return JSONResponse({"error": text}, status_code=code)


async def read_object(request: Request):
    try:
        result = await request.json()
        return result if type(result) is dict else {}
    except (ValueError, UnicodeDecodeError):
        return {}


@app.post("/rooms")
async def add_room(request: Request):
    global room_counter
    body = await read_object(request)
    number = body.get("number")
    if type(number) is not int or number < 1:
        return fail(400, "number must be a positive integer")
    if number in (room.number for room in room_data.values()):
        return fail(409, "duplicate room number")
    room_counter += 1
    room_data[room_counter] = Room(number)
    return {"id": room_counter}


@app.post("/rooms/{room_id}/intervals")
async def add_slot(room_id: int, request: Request):
    global slot_counter
    current = room_data.get(room_id)
    if current is None:
        return fail(404, "unknown room")
    body = await read_object(request)
    start = body.get("start")
    end = body.get("end")
    kind = body.get("kind")
    if type(start) is not int or type(end) is not int or type(kind) is not str:
        return fail(400, "missing or incorrect field type")
    if kind not in {"meeting", "blocked"}:
        return fail(422, "invalid kind")
    if start < 0 or end > 1440 or start >= end:
        return fail(400, "time bounds are invalid")
    for slot in current.slots:
        if max(start, slot["start"]) < min(end, slot["end"]):
            return fail(409, "time range conflicts")
    slot_counter += 1
    current.slots.append(
        {"id": slot_counter, "start": start, "end": end, "kind": kind}
    )
    return {"id": slot_counter}


@app.get("/rooms/{room_id}/intervals")
def get_slots(room_id: int):
    current = room_data.get(room_id)
    if current is None:
        return fail(404, "unknown room")
    return {
        "intervals": sorted(
            current.slots, key=lambda slot: (slot["start"], slot["id"])
        )
    }


@app.delete("/rooms/{room_id}/intervals/{interval_id}")
def remove_slot(room_id: int, interval_id: int):
    current = room_data.get(room_id)
    if current is None:
        return fail(404, "unknown room")
    for index, slot in enumerate(current.slots):
        if slot["id"] == interval_id:
            current.slots.pop(index)
            return {"id": interval_id, "status": "deleted"}
    return fail(404, "unknown interval")
