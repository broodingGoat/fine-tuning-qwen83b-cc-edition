import re
from collections import Counter

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
documents = {}
next_id = 1


def failure(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def lookup(doc_id):
    return documents.get(doc_id)


@app.post("/documents")
async def add_document(request: Request):
    global next_id
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return failure(400, "invalid JSON")
    if not isinstance(data, dict):
        return failure(400, "expected a JSON object")
    if not isinstance(data.get("text"), str):
        return failure(400, "text must be a string")
    mode = data.get("case_mode")
    if not isinstance(mode, str):
        return failure(400, "case_mode must be a string")
    if mode not in ("lower", "preserve"):
        return failure(400, "case_mode must be one of: lower, preserve")

    tokens = re.findall(r"[A-Za-z0-9]+", data["text"])
    if mode == "lower":
        tokens = [token.lower() for token in tokens]
    doc_id = next_id
    next_id += 1
    documents[doc_id] = tokens
    return JSONResponse(status_code=201, content={"id": doc_id})


@app.get("/documents/{id}/words")
def words(id: int):
    tokens = lookup(id)
    if tokens is None:
        return failure(404, "document not found")
    return {"id": id, "total": len(tokens), "counts": dict(Counter(tokens))}


@app.get("/documents/{id}/ngrams")
def ngrams(id: int, request: Request):
    raw = request.query_params.get("n")
    try:
        if raw is None:
            raise ValueError
        n = int(raw)
        if str(n) != raw and not (raw.startswith("+") and str(n) == raw[1:]):
            raise ValueError
    except ValueError:
        return failure(400, "n must be an integer")
    if n < 1 or n > 3:
        return failure(400, "n must be between 1 and 3")
    tokens = lookup(id)
    if tokens is None:
        return failure(404, "document not found")
    counts = Counter(
        " ".join(tokens[i:i + n]) for i in range(len(tokens) - n + 1)
    )
    return {"id": id, "n": n, "total": sum(counts.values()),
            "counts": dict(counts)}


@app.delete("/documents/{id}")
def remove_document(id: int):
    if id not in documents:
        return failure(404, "document not found")
    del documents[id]
    return {"id": id, "status": "deleted"}
