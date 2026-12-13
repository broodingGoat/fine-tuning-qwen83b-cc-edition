"""Clean train-task pool for the cc-v1 self-training trial (pre-registered in PREREG.md).
Excludes: packs whose tests read app.state.<x> the prompt never states (hidden requirement),
clock-dependent packs, the flaky coworking-access-700026, leak-dropped tasks, packs with task_problems,
and the 4 pilot-found pack defects. Writes POOL.json."""
import os, re, json, sys
sys.path.insert(0, os.getcwd())
import yaml, prepare
ROOT = 'data/tasks/train'
CLOCK = re.compile(r"date\.today\(\)|datetime\.(now|utcnow|today)\(\)|time\.time\(\)|strftime")
FLAKY = {'coworking-access-700026'}
PILOT_DEFECTS = {'visitor-log-700115', 'telehealth-notes-3100015', 'wire-fraud-alerts-700091',
                 'repo-ai-assistant-trace-sharing-1100025'}
leak = set(json.load(open('leak_check_record.json'))['drop_train_tasks'])
locked = prepare.load_locked_rules()
keep, why = [], {}
for t in sorted(os.listdir(ROOT)):
    d = f'{ROOT}/{t}'
    tf = f'{d}/tests/test_app.py'
    tests = ''.join(open(os.path.join(d, 'tests', f)).read() for f in os.listdir(d + '/tests')
                    if f.endswith('.py') and f != 'integrations.py') if os.path.isdir(d + '/tests') else ''
    p = open(f'{d}/task.yaml').read()
    attrs = set(re.findall(r'app\.state\.(\w+)', open(tf).read())) if os.path.exists(tf) else set()
    r = []
    if attrs and not (all(a in p for a in attrs) and 'state' in p): r.append('hidden app.state')
    if CLOCK.search(tests): r.append('clock')
    if t in FLAKY: r.append('flaky')
    if t in leak: r.append('leak-dropped')
    if t in PILOT_DEFECTS: r.append('pilot pack defect')
    try:
        probs = prepare.task_problems(prepare.read_task(d), locked)
    except Exception as e:
        probs = [f'load error {e}']
    if probs: r.append('task_problems')
    if r: why[t] = r
    else: keep.append(t)
fam = lambda t: re.sub(r'-\d+$', '', t)
out = {'kept': keep, 'n_kept': len(keep), 'families_kept': len({fam(t) for t in keep}),
       'excluded': why, 'n_excluded': len(why)}
json.dump(out, open('experiments/selftrain/POOL.json', 'w'), indent=1)
from collections import Counter
print(len(keep), 'kept,', out['families_kept'], 'families;', len(why), 'excluded:',
      Counter(x for v in why.values() for x in v))
