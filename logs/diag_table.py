"""Paired table for the prompt diagnostic. Usage: uv run --offline python logs/diag_table.py DIAGDIR
Reads DIAGDIR/val_dump_{a,b,c}.json plus logs/rules_diag_{a,b,c}.json (rule_report --json output)."""
import json, sys, collections
sys.path.insert(0, ".")
from prepare import extract_code
D = sys.argv[1]
rows, rules = {}, {}
for c in "abc":
    d = json.load(open(f"{D}/val_dump_{c}.json")); r = json.load(open(f"logs/rules_diag_{c}.json"))
    rules[c] = {(x["task_id"], k): v["status"] for x in r for k, v in x["rules"].items()}
    con = collections.Counter(v for (t, k), v in rules[c].items() if k == "CON-01")
    allr = collections.Counter(rules[c].values())
    rows[c] = dict(complete=sum(extract_code(x["text"]) is not None and x["finish"] != "length" for x in d),
                   func=sum(x["result"]["functional_ok"] for x in d), strict=sum(x["result"]["strict_pass"] for x in d),
                   con=f"{con['passed']}/{con['violated']}/{con['blocked']}", all=f"{allr['passed']}/{allr['violated']}/{allr['blocked']}")
print("| condition | complete outputs | functional | strict | consent p/v/b | all rules p/v/b |")
print("|---|---|---|---|---|---|")
for c, name in zip("abc", ["a original", "b + contract", "c + skeleton"]):
    x = rows[c]; print(f"| {name} | {x['complete']} | {x['func']} | {x['strict']} | {x['con']} | {x['all']} |")
for c in "bc":
    print(f"\nChecks blocked under a -> under {c}:")
    blk = [k for k, v in rules["a"].items() if v == "blocked"]
    tr = collections.Counter(rules[c][k] for k in blk)
    print(f"  {len(blk)} blocked -> passed {tr['passed']}, violated {tr['violated']}, still blocked {tr['blocked']}")
    for rule in sorted({k[1] for k in blk}):
        t2 = collections.Counter(rules[c][k] for k in blk if k[1] == rule)
        print(f"    {rule}: passed {t2['passed']}, violated {t2['violated']}, blocked {t2['blocked']}")
    va = [k for k, v in rules["a"].items() if v == "violated"]
    tv = collections.Counter(rules[c][k] for k in va)
    pa = [k for k, v in rules["a"].items() if v == "passed"]
    tp = collections.Counter(rules[c][k] for k in pa)
    print(f"  {len(va)} violated under a -> passed {tv['passed']}, violated {tv['violated']}, blocked {tv['blocked']} (unresolved)")
    print(f"  {len(pa)} passed under a -> passed {tp['passed']}, violated {tp['violated']}, blocked {tp['blocked']}")
