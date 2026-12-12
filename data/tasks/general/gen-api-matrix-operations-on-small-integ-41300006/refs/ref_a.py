from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
grids = {}
next_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


@app.exception_handler(RequestValidationError)
async def validation_error(request, exception):
    return error(422, "invalid input")


def valid_grid(value):
    if not isinstance(value, list) or not 1 <= len(value) <= 4:
        return False
    if not all(isinstance(row, list) for row in value):
        return False
    width = len(value[0])
    if not 1 <= width <= 4:
        return False
    return all(
        len(row) == width
        and all(type(cell) is int and -9 <= cell <= 9 for cell in row)
        for row in value
    )


async def fields(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


@app.post("/grids", status_code=201)
async def create(request: Request):
    global next_id
    body = await fields(request)
    if body is None or not valid_grid(body.get("grid")):
        return error(422, "invalid input")
    grid_id = next_id
    next_id += 1
    grids[grid_id] = [row[:] for row in body["grid"]]
    return {"id": grid_id}


@app.get("/grids/{id}")
def read(id: int):
    if id not in grids:
        return error(404, "not found")
    return {"id": id, "grid": grids[id]}


@app.post("/grids/{id}/add")
async def add(id: int, request: Request):
    if id not in grids:
        return error(404, "not found")
    body = await fields(request)
    if body is None or not valid_grid(body.get("grid")):
        return error(422, "invalid input")
    incoming = body["grid"]
    current = grids[id]
    if len(incoming) != len(current) or len(incoming[0]) != len(current[0]):
        return error(422, "invalid input")
    grids[id] = [
        [a + b for a, b in zip(old_row, new_row)]
        for old_row, new_row in zip(current, incoming)
    ]
    return {"id": id, "grid": grids[id]}


@app.post("/grids/{id}/transform")
async def transform(id: int, request: Request):
    if id not in grids:
        return error(404, "not found")
    body = await fields(request)
    if body is None or not isinstance(body.get("mode"), str):
        return error(422, "invalid input")
    mode = body["mode"]
    grid = grids[id]
    if mode == "transpose":
        result = [list(column) for column in zip(*grid)]
    elif mode == "rotate_cw":
        result = [list(column) for column in zip(*grid[::-1])]
    elif mode == "flip_horizontal":
        result = [row[::-1] for row in grid]
    else:
        return error(422, "invalid mode")
    grids[id] = result
    return {"id": id, "grid": result}


@app.delete("/grids/{id}")
def delete(id: int):
    if id not in grids:
        return error(404, "not found")
    del grids[id]
    return {"id": id, "status": "deleted"}
