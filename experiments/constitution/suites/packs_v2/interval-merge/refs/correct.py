from typing import List
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, conlist
app = FastAPI()
class M(BaseModel):
    intervals: List[conlist(int, min_length=2, max_length=2)]
@app.post("/merge")
def merge(m: M):
    if any(a > b for a, b in m.intervals):
        return JSONResponse(status_code=400, content={"error": "start must not exceed end"})
    out = []
    for a, b in sorted(m.intervals):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return {"intervals": out}
