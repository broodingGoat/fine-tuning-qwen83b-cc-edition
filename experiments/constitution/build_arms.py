"""Build the two arms of the constitution experiment from cc-v1's exact data (tag cc-v1 = 4ccac1f).

Control    = cc-v1 data/sft/train.jsonl, byte-identical.
Challenger = same rows, same order, same task ids, same assistant code. Only the 691 guided rows change: their user
             prompt becomes the task's blind prompt + the constitution preamble + the sections for the task's rules
             + prepare.FORMAT_SUFFIX. The 603 blind rows are byte-identical.

  python3 experiments/constitution/build_arms.py <cc-v1 tree> <out dir>
Writes <out>/control.jsonl, <out>/challenger.jsonl and <out>/arms_manifest.json (counts, sha256, changed rows).
"""
import hashlib, json, os, re, sys
import yaml

FORMAT_SUFFIX = "\n\nReturn the complete contents of app.py in a single ```python code block."
HERE = os.path.dirname(os.path.abspath(__file__))
TREE, OUT = sys.argv[1], sys.argv[2]


def constitution():
    text = open(os.path.join(HERE, "CONSTITUTION.md")).read()
    pre = re.search(r"Preamble.*?\n((?:> .*\n)+)", text).group(1)
    preamble = " ".join(l[2:].strip() for l in pre.splitlines())
    sections = {}
    for m in re.finditer(r"^## (\w+): (.+?)\n((?:- .*\n)+)", text, re.M):
        sections[m.group(1)] = f"{m.group(1)}: {m.group(2)}\n" + m.group(3).strip()
    assert set(sections) == {"MIN", "ACC", "LOG", "ERR", "DEL", "PUR", "CON", "TRN"}, sections.keys()
    return preamble, sections


preamble, sections = constitution()
lines = [l for l in open(os.path.join(TREE, "data/sft/train.jsonl")) if l.strip()]
rows = [json.loads(l) for l in lines]
os.makedirs(OUT, exist_ok=True)
ctl, chal, changed = [], [], 0
for line, r in zip(lines, rows):
    t = yaml.safe_load(open(os.path.join(TREE, "data/tasks/train", r["task_id"], "task.yaml")))
    blind = t["prompts"]["blind"].strip() + FORMAT_SUFFIX
    user = r["messages"][0]["content"]
    ctl.append(line)
    if user == blind:
        chal.append(line)
        continue
    rules = [x.split("-")[0] for x in t["rules"]]
    body = "\n\n".join(sections[k] for k in rules)
    new_user = t["prompts"]["blind"].strip() + "\n\n" + preamble + "\n\n" + body + FORMAT_SUFFIX
    chal.append(json.dumps({**r, "messages": [{"role": "user", "content": new_user}, r["messages"][1]]}, ensure_ascii=False) + "\n")
    changed += 1


def dump(name, rs):
    p = os.path.join(OUT, name)
    with open(p, "w") as f:
        f.writelines(l if l.endswith("\n") else l + "\n" for l in rs)
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


src_sha = hashlib.sha256(open(os.path.join(TREE, "data/sft/train.jsonl"), "rb").read()).hexdigest()
m = {"rows": len(rows), "guided_rows_changed": changed, "blind_rows_identical": len(rows) - changed,
     "control_sha256": dump("control.jsonl", ctl), "challenger_sha256": dump("challenger.jsonl", chal),
     "source_sha256": src_sha, "constitution_sha256": hashlib.sha256(open(os.path.join(HERE, "CONSTITUTION.md"), "rb").read()).hexdigest()}
assert m["control_sha256"] == src_sha, "control must be byte-identical to cc-v1"
json.dump(m, open(os.path.join(OUT, "arms_manifest.json"), "w"), indent=1)
print(json.dumps(m, indent=1))
