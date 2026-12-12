from hashlib import sha256

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
entries = []
counter = 0


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"error": "invalid input"}, status_code=422)


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def fields(request, types):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    if any(field not in data or type(data[field]) is not kind
           for field, kind in types.items()):
        return None
    return data


def find(flag_id):
    return next((entry for entry in entries if entry["id"] == flag_id), None)


def settings_error(data):
    if data["state"] not in ("active", "paused"):
        return error(400, "state must be one of: active, paused")
    if not 0 <= data["percentage"] <= 100:
        return error(400, "percentage must be between 0 and 100")
    return None


@app.post("/flags")
async def create(request: Request):
    global counter
    data = await fields(request, {"key": str, "state": str, "percentage": int})
    if data is None:
        return error(422, "invalid input")
    if not data["key"]:
        return error(400, "key must not be empty")
    problem = settings_error(data)
    if problem is not None:
        return problem
    if any(entry["key"] == data["key"] for entry in entries):
        return error(400, "key already exists")
    counter += 1
    entries.append({
        "id": counter, "key": data["key"],
        "state": data["state"], "percentage": data["percentage"],
    })
    return {"id": counter}


@app.get("/flags")
def all_flags():
    return {"flags": [dict(entry) for entry in entries]}


@app.get("/flags/{flag_id}")
def one_flag(flag_id: int):
    entry = find(flag_id)
    return dict(entry) if entry is not None else error(404, "flag not found")


@app.put("/flags/{flag_id}")
async def update(flag_id: int, request: Request):
    data = await fields(request, {"state": str, "percentage": int})
    if data is None:
        return error(422, "invalid input")
    entry = find(flag_id)
    if entry is None:
        return error(404, "flag not found")
    problem = settings_error(data)
    if problem is not None:
        return problem
    entry["state"] = data["state"]
    entry["percentage"] = data["percentage"]
    return dict(entry)


@app.post("/flags/{flag_id}/evaluate")
async def evaluate(flag_id: int, request: Request):
    data = await fields(request, {"bucket_key": str})
    if data is None:
        return error(422, "invalid input")
    entry = find(flag_id)
    if entry is None:
        return error(404, "flag not found")
    if not data["bucket_key"]:
        return error(400, "bucket_key must not be empty")
    bucket = int.from_bytes(
        sha256(f'{entry["key"]}:{data["bucket_key"]}'.encode()).digest(), "big"
    ) % 100
    return {
        "enabled": entry["state"] == "active" and bucket < entry["percentage"],
        "bucket": bucket,
    }


@app.delete("/flags/{flag_id}")
def delete(flag_id: int):
    entry = find(flag_id)
    if entry is None:
        return error(404, "flag not found")
    entries.remove(entry)
    return {"deleted": True}
