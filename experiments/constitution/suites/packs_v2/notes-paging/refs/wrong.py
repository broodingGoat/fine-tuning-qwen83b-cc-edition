from fastapi import FastAPI, Query
from pydantic import BaseModel
app = FastAPI()
_n = []
class N(BaseModel):
    text: str
@app.post("/notes", status_code=201)
def add(n: N):
    i = len(_n) + 1; _n.append({"id": i, "text": n.text}); return {"id": i}
@app.get("/notes")
def lst(limit: int = Query(10, ge=1, le=50), offset: int = Query(0, ge=0)):
    return {"items": _n[offset + 1:offset + 1 + limit] if offset else _n[:limit], "total": len(_n)}
