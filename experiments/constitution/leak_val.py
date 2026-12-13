"""Exact/8-gram leak check (prepare.leak_check) and meaning-similarity row check (prepare.semantic_leak_rows) of an
arm's SFT rows against the 48 val prompts. Prints counts only, never val text.
  python experiments/constitution/leak_val.py <arm.jsonl> <cc-v1 tree>"""
import json, os, sys
sys.path.insert(0, os.getcwd())
import prepare as P
rows = [json.loads(l) for l in open(sys.argv[1])]
val = [P.read_task(d) for d in P.list_task_dirs(P.SPLIT_DIRS["val"])]
train = [P.read_task(d) for d in P.list_task_dirs(os.path.join(sys.argv[2], "data/tasks/train"))]
leaks = P.leak_check(val, train, rows)
print(f"{sys.argv[1]}: exact/8-gram leaks vs val: {len(leaks)}")
for l in leaks[:20]:
    print("  ", l.split(":")[0][:120])
try:
    sem = P.semantic_leak_rows(val, [{"id": str(i), "messages": r["messages"]} for i, r in enumerate(rows)])
    print(f"semantic (>{P.SEMANTIC_LEAK_THRESHOLD}) rows flagged vs val: {len(sem)}")
except ImportError as e:
    print("semantic check unavailable:", e)
