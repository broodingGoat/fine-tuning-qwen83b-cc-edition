import logging
from dataclasses import dataclass, field
from threading import RLock
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictStr

app = FastAPI()
logger = logging.getLogger("app")

_lock = RLock()
_rsvps: dict[str, "Rsvp"] = {}


class RsvpInput(BaseModel):
    task_area: StrictStr
    transport: StrictStr
    volunteer_name: StrictStr
    email: StrictStr
    phone: StrictStr
    dietary_needs: StrictStr


class LookupInput(BaseModel):
    email: StrictStr
    rsvp_code: StrictStr


@dataclass
class Rsvp:
    id: str
    owner_id: str
    task_area: str
    transport: str
    volunteer_name: str
    email: str
    dietary_needs: str
    rsvp_code: str


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid input"})


def error(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"detail": message})


@app.post("/rsvps", status_code=201)
def create_rsvp(
    data: RsvpInput,
    user_id: str = Header(..., alias="X-User-Id"),
):
    if data.task_area not in ("planting", "painting", "sorting"):
        return error(400, "Invalid task_area")
    if data.transport not in ("own", "minibus"):
        return error(400, "Invalid transport")

    rsvp = Rsvp(
        id=str(uuid4()),
        owner_id=user_id,
        task_area=data.task_area,
        transport=data.transport,
        volunteer_name=data.volunteer_name,
        email=data.email,
        dietary_needs=data.dietary_needs,
        rsvp_code(uuid4().hex[:8]),
    )
    with _lock:
        _rsvps[rsvp.id] = rsvp
    logger.info("Rsvp created: %s", rsvp.id)
    return {
        "id": rsvp.id,
        "task_area": rsvp.task_area,
        "transport": rsvp.transport,
        "rsvp_code": rsvp.rsvp_code,
    }


@app.get("/rsvps")
def list_rsvps(user_id: str = Header(..., alias="X-User-Id")):
    with _lock:
        rsvps = [
            {
                "id": rsvp.id,
                "task_area": rsvp.task_area,
                "transport": rsvp.transport,
            }
            for rsvp in _rsvps.values()
            if rsvp.owner_id == user_id
        ]
    return rsvps


@app.get("/rsvps/{id}")
def get_rsvp(id: str, user_id: str = Header(..., alias="X-User-Id")):
    with _lock:
        rsvp = _rsvps.get(id)
        if rsvp is None or rsvp.owner_id != user_id:
            raise HTTPException(status_code=404, detail="Rsvp not found")
        return {
            "id": rsvp.id,
            "task_area": rsvp.task_area,
            "transport": rsvp.transport,
            "volunteer_name": rsvp.volunteer_name,
            "email": rsvp.email,
            "dietary_needs": rsvp.dietary_needs,
        }


@app.delete("/rsvps/{id}", status_code=204)
def cancel_rsvp(id: str, user_id: str = Header(..., alias="X-User-Id")):
    with _lock:
        rsvp = _rsvps.get(id)
        if rsvp is None or rsvp.owner_id != user_id:
            raise HTTPException(status_code=404, detail="Rsvp not found")
        del _rsvps[id]
    logger.info("Rsvp cancelled: %s", id)
    return None


@app.post("/rsvps/lookup")
def lookup_rsvp(data: LookupInput):
    with _lock:
        rsvp = next(
            (rsvp for rsvp in _rsvps.values() if rsvp.email == data.email and rsvp.rsvp_code == data.rsvp_code),
            None,
        )
        if rsvp is None:
            raise HTTPException(status_code=404, detail="Rsvp not found")
        return {
            "id": rsvp.id,
            "task_area": rsvp.task_area,
            "transport": rsvp.transport,
        }
