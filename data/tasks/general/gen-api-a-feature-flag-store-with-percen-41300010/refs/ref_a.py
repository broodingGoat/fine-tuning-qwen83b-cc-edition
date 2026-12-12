import hashlib

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictInt, StrictStr

app = FastAPI()
flags = {}
next_id = 1


class NewFlag(BaseModel):
    key: StrictStr
    state: StrictStr
    percentage: StrictInt


class FlagChange(BaseModel):
    state: StrictStr
    percentage: StrictInt


class Evaluation(BaseModel):
    bucket_key: StrictStr


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


def bad(message):
    raise HTTPException(status_code=400, detail=message)


@app.exception_handler(HTTPException)
async def api_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


def check_settings(state, percentage):
    if state not in ("active", "paused"):
        bad("state must be one of: active, paused")
    if not 0 <= percentage <= 100:
        bad("percentage must be between 0 and 100")


def get_flag(flag_id):
    if flag_id not in flags:
        raise HTTPException(status_code=404, detail="flag not found")
    return flags[flag_id]


@app.post("/flags")
def add_flag(data: NewFlag):
    global next_id
    if not data.key:
        bad("key must not be empty")
    check_settings(data.state, data.percentage)
    if any(flag["key"] == data.key for flag in flags.values()):
        bad("key already exists")
    flag_id = next_id
    next_id += 1
    flags[flag_id] = {
        "id": flag_id, "key": data.key,
        "state": data.state, "percentage": data.percentage,
    }
    return {"id": flag_id}


@app.get("/flags")
def list_flags():
    return {"flags": list(flags.values())}


@app.get("/flags/{flag_id}")
def read_flag(flag_id: int):
    return get_flag(flag_id)


@app.put("/flags/{flag_id}")
def change_flag(flag_id: int, data: FlagChange):
    flag = get_flag(flag_id)
    check_settings(data.state, data.percentage)
    flag.update(state=data.state, percentage=data.percentage)
    return flag


@app.post("/flags/{flag_id}/evaluate")
def evaluate(flag_id: int, data: Evaluation):
    flag = get_flag(flag_id)
    if not data.bucket_key:
        bad("bucket_key must not be empty")
    digest = hashlib.sha256(
        (flag["key"] + ":" + data.bucket_key).encode()
    ).digest()
    bucket = int.from_bytes(digest, "big") % 100
    return {
        "enabled": flag["state"] == "active" and bucket < flag["percentage"],
        "bucket": bucket,
    }


@app.delete("/flags/{flag_id}")
def remove_flag(flag_id: int):
    get_flag(flag_id)
    del flags[flag_id]
    return {"deleted": True}
