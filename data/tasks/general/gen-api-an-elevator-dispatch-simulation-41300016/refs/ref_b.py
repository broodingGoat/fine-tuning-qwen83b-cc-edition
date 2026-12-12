from dataclasses import dataclass
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse


@dataclass
class Elevator:
    id: int
    floor: int
    mode: str

    def view(self):
        return {"id": self.id, "floor": self.floor, "mode": self.mode}


@dataclass
class Call:
    id: int
    floor: int
    direction: str
    elevator_id: Optional[int] = None

    def view(self):
        return {
            "id": self.id,
            "floor": self.floor,
            "direction": self.direction,
            "status": "pending" if self.elevator_id is None else "assigned",
            "elevator_id": self.elevator_id,
        }


class DispatchState:
    def __init__(self):
        self.elevators = []
        self.calls = []

    def elevator(self, identifier):
        if 1 <= identifier <= len(self.elevators):
            return self.elevators[identifier - 1]
        raise HTTPException(status_code=404, detail="elevator not found")

    def call(self, identifier):
        if 1 <= identifier <= len(self.calls):
            return self.calls[identifier - 1]
        raise HTTPException(status_code=404, detail="call not found")


state = DispatchState()
app = FastAPI()


@app.exception_handler(HTTPException)
async def http_error(request, exception):
    return JSONResponse(
        status_code=exception.status_code,
        content={"error": exception.detail},
    )


def reject(message):
    raise HTTPException(status_code=400, detail=message)


async def fields(request):
    try:
        value = await request.json()
    except Exception:
        reject("expected a JSON object")
    if not isinstance(value, dict):
        reject("expected a JSON object")
    return value


def check_floor(data):
    floor = data.get("floor")
    if type(floor) is not int or floor < 0 or floor > 20:
        reject("floor must be an integer from 0 to 20")
    return floor


def check_option(data, key, options):
    value = data.get(key)
    if not isinstance(value, str):
        reject(f"{key} must be a string")
    if value not in options:
        reject(f"{key} must be one of: {', '.join(options)}")
    return value


@app.post("/elevators", status_code=201)
async def create_elevator(request: Request):
    data = await fields(request)
    floor = check_floor(data)
    mode = check_option(data, "mode", ("active", "offline"))
    identifier = len(state.elevators) + 1
    state.elevators.append(Elevator(identifier, floor, mode))
    return {"id": identifier}


@app.get("/elevators/{id}")
def get_elevator(id: int):
    return state.elevator(id).view()


@app.patch("/elevators/{id}/mode")
async def set_mode(id: int, request: Request):
    elevator = state.elevator(id)
    data = await fields(request)
    elevator.mode = check_option(data, "mode", ("active", "offline"))
    return elevator.view()


@app.post("/calls", status_code=201)
async def create_call(request: Request):
    data = await fields(request)
    floor = check_floor(data)
    direction = check_option(data, "direction", ("up", "down"))
    identifier = len(state.calls) + 1
    state.calls.append(Call(identifier, floor, direction))
    return {"id": identifier}


@app.get("/calls/{id}")
def get_call(id: int):
    return state.call(id).view()


@app.post("/dispatch")
def dispatch():
    call = next((item for item in state.calls if item.elevator_id is None), None)
    if call is None:
        raise HTTPException(status_code=409, detail="no queued calls")
    candidates = (item for item in state.elevators if item.mode == "active")
    elevator = min(
        candidates,
        key=lambda item: (abs(item.floor - call.floor), item.id),
        default=None,
    )
    if elevator is None:
        raise HTTPException(status_code=409, detail="no active elevators")
    distance = abs(elevator.floor - call.floor)
    call.elevator_id = elevator.id
    elevator.floor = call.floor
    return {"call_id": call.id, "elevator_id": elevator.id, "distance": distance}
