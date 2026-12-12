import itertools
import json
import re

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
records = {}
ids = itertools.count(1)
token_pattern = re.compile(r"[A-Za-z0-9]+")


def error(code, detail):
    return JSONResponse({"error": detail}, status_code=code)


async def read_input(request):
    try:
        value = json.loads(await request.body())
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def tally(items):
    result = {}
    for item in items:
        result[item] = result.get(item, 0) + 1
    return result


@app.post("/documents")
async def create(request: Request):
    payload = await read_input(request)
    if payload is None:
        return error(400, "expected a JSON object")
    text = payload.get("text")
    mode = payload.get("case_mode")
    if type(text) is not str:
        return error(400, "text must be a string")
    if type(mode) is not str:
        return error(400, "case_mode must be a string")
    if mode not in {"lower", "preserve"}:
        return error(400, "case_mode must be one of: lower, preserve")

    words = token_pattern.findall(text)
    if mode == "lower":
        words = list(map(str.lower, words))
    by_size = {}
    for size in (1, 2, 3):
        groups = (
            " ".join(words[start:start + size])
            for start in range(max(0, len(words) - size + 1))
        )
        by_size[size] = tally(groups)
    doc_id = next(ids)
    records[doc_id] = (len(words), by_size)
    return JSONResponse({"id": doc_id}, status_code=201)


@app.get("/documents/{id}/words")
def get_words(id: int):
    record = records.get(id)
    if record is None:
        return error(404, "document not found")
    length, counts = record
    return {"id": id, "total": length, "counts": counts[1]}


@app.get("/documents/{id}/ngrams")
def get_ngrams(id: int, request: Request):
    values = request.query_params.getlist("n")
    if not values or not re.fullmatch(r"[+-]?[0-9]+", values[-1]):
        return error(400, "n must be an integer")
    size = int(values[-1])
    if size not in (1, 2, 3):
        return error(400, "n must be between 1 and 3")
    record = records.get(id)
    if record is None:
        return error(404, "document not found")
    counts = record[1][size]
    return {"id": id, "n": size, "total": sum(counts.values()),
            "counts": counts}


@app.delete("/documents/{id}")
def delete(id: int):
    if id not in records:
        return error(404, "document not found")
    records.pop(id)
    return {"id": id, "status": "deleted"}
