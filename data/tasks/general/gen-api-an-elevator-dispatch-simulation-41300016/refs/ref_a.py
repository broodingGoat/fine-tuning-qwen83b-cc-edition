from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
elevators = {}
calls = {}


def failure(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body_object(request):
    try:
        value = await request.json()
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def floor_error(value):
    return type(value) is not int or not 0 <= value <= 20


def choice_error(data, field, choices):
    if field not in data or not isinstance(data[field], str):
        return f"{field} must be a string"
    if data[field] not in choices:
        return f"{field} must be one of: {', '.join(choices)}"
    return None


@app.post("/elevators")
async def add_elevator(request: Request):
    data = await body_object(request)
    if data is None:
        return failure(400, "expected a JSON object")
    if floor_error(data.get("floor")):
        return failure(400, "floor must be an integer from 0 to 20")
    error = choice_error(data, "mode", ("active", "offline"))
    if error:
        return failure(400, error)
    identifier = len(elevators) + 1
    elevators[identifier] = {"id": identifier, "floor": data["floor"], "mode": data["mode"]}
    return JSONResponse(status_code=201, content={"id": identifier})


@app.get("/elevators/{id}")
def read_elevator(id: int):
    elevator = elevators.get(id)
    if elevator is None:
        return failure(404, "elevator not found")
    return elevator


@app.patch("/elevators/{id}/mode")
async def change_mode(id: int, request: Request):
    elevator = elevators.get(id)
    if elevator is None:
        return failure(404, "elevator not found")
    data = await body_object(request)
    if data is None:
        return failure(400, "expected a JSON object")
    error = choice_error(data, "mode", ("active", "offline"))
    if error:
        return failure(400, error)
    elevator["mode"] = data["mode"]
    return elevator


@app.post("/calls")
async def add_call(request: Request):
    data = await body_object(request)
    if data is None:
        return failure(400, "expected a JSON object")
    if floor_error(data.get("floor")):
        return failure(400, "floor must be an integer from 0 to 20")
    error = choice_error(data, "direction", ("up", "down"))
    if error:
        return failure(400, error)
    identifier = len(calls) + 1
    calls[identifier] = {
        "id": identifier, "floor": data["floor"], "direction": data["direction"],
        "status": "pending", "elevator_id": None,
    }
    return JSONResponse(status_code=201, content={"id": identifier})


@app.get("/calls/{id}")
def read_call(id: int):
    call = calls.get(id)
    if call is None:
        return failure(404, "call not found")
    return call


@app.post("/dispatch")
def dispatch():
    call = next((item for item in calls.values() if item["status"] == "pending"), None)
    if call is None:
        return failure(409, "no queued calls")
    active = [item for item in elevators.values() if item["mode"] == "active"]
    if not active:
        return failure(409, "no active elevators")
    elevator = min(active, key=lambda item: (abs(item["floor"] - call["floor"]), item["id"]))
    distance = abs(elevator["floor"] - call["floor"])
    elevator["floor"] = call["floor"]
    call["status"] = "assigned"
    call["elevator_id"] = elevator["id"]
    return {"call_id": call["id"], "elevator_id": elevator["id"], "distance": distance}
