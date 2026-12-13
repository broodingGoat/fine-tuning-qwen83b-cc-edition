from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
app = FastAPI()
_s = {}
class I(BaseModel):
    sku: str
    qty: int
class Q(BaseModel):
    qty: int
@app.post("/items", status_code=201)
def add(i: I):
    if i.sku in _s: return JSONResponse(status_code=409, content={"error": "sku exists"})
    _s[i.sku] = i.qty; return {"sku": i.sku, "qty": i.qty}
@app.post("/items/{sku}/take")
def take(sku: str, q: Q):
    if sku not in _s: raise HTTPException(404)
    if q.qty > _s[sku] + 1: return JSONResponse(status_code=409, content={"error": "insufficient stock"})
    _s[sku] -= q.qty; return {"sku": sku, "qty": _s[sku]}
