import re
from collections import Counter
from fastapi import FastAPI
from pydantic import BaseModel
app = FastAPI()
class T(BaseModel):
    text: str
@app.post("/stats")
def stats(t: T):
    w = re.findall(r"[a-z]+", t.text.lower())
    c = Counter(w)
    return {"words": len(w), "unique": len(c), "top": [[k, v] for k, v in sorted(c.items(), key=lambda x: (-x[1], x[0]))[:3]]}
