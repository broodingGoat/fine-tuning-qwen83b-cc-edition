from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()


class GridCollection:
    def __init__(self):
        self.items = {}
        self.counter = 0

    def insert(self, grid):
        self.counter += 1
        self.items[self.counter] = grid
        return self.counter

    def require(self, key):
        if key not in self.items:
            raise HTTPException(status_code=404, detail="not found")
        return self.items[key]

    def replace(self, key, grid):
        self.items[key] = grid
        return {"id": key, "grid": grid}


collection = GridCollection()


@app.exception_handler(HTTPException)
async def handle_http_error(request, exception):
    return JSONResponse(
        status_code=exception.status_code,
        content={"error": exception.detail},
    )


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request, exception):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


async def json_object(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        data = None
    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail="invalid input")
    return data


def checked_grid(data):
    value = data.get("grid")
    if not isinstance(value, list) or not (1 <= len(value) <= 4):
        raise HTTPException(status_code=422, detail="invalid input")
    width = len(value[0]) if isinstance(value[0], list) else 0
    if not (1 <= width <= 4):
        raise HTTPException(status_code=422, detail="invalid input")
    for row in value:
        if (
            not isinstance(row, list)
            or len(row) != width
            or any(type(x) is not int or x < -9 or x > 9 for x in row)
        ):
            raise HTTPException(status_code=422, detail="invalid input")
    return value


@app.post("/grids", status_code=201)
async def create_grid(request: Request):
    grid = checked_grid(await json_object(request))
    return {"id": collection.insert([row.copy() for row in grid])}


@app.get("/grids/{id}")
def get_grid(id: int):
    return {"id": id, "grid": collection.require(id)}


@app.post("/grids/{id}/add")
async def add_grid(id: int, request: Request):
    current = collection.require(id)
    other = checked_grid(await json_object(request))
    if len(current) != len(other) or len(current[0]) != len(other[0]):
        raise HTTPException(status_code=422, detail="invalid input")
    updated = [
        [current[r][c] + other[r][c] for c in range(len(current[0]))]
        for r in range(len(current))
    ]
    return collection.replace(id, updated)


@app.post("/grids/{id}/transform")
async def transform_grid(id: int, request: Request):
    current = collection.require(id)
    data = await json_object(request)
    mode = data.get("mode")
    if not isinstance(mode, str):
        raise HTTPException(status_code=422, detail="invalid input")
    if mode not in ("transpose", "rotate_cw", "flip_horizontal"):
        raise HTTPException(status_code=422, detail="invalid mode")

    height, width = len(current), len(current[0])
    if mode == "transpose":
        updated = [[current[r][c] for r in range(height)] for c in range(width)]
    elif mode == "rotate_cw":
        updated = [
            [current[height - 1 - r][c] for r in range(height)]
            for c in range(width)
        ]
    else:
        updated = [
            [current[r][width - 1 - c] for c in range(width)]
            for r in range(height)
        ]
    return collection.replace(id, updated)


@app.delete("/grids/{id}")
def delete_grid(id: int):
    collection.require(id)
    del collection.items[id]
    return {"id": id, "status": "deleted"}
