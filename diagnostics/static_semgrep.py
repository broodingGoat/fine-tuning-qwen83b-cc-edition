"""Semgrep flags on runtime-blocked DEL/PUR/TRN checks (see STATIC_EVIDENCE_DEL_PUR_TRN.md). Usage: uv run --offline python diagnostics/static_semgrep.py <dir with jd/ filtered dumps>"""
import json,os,sys,glob,collections
sys.path.insert(0,'.')
import prepare
S=sys.argv[1]; V2='snapshots/frozen_eval_v2/rules/'
rulesf={'base':V2+'base_qwen3_8b.json','glimmer':V2+'muse_glimmer_30b.json'}
for n in ('s42_4ccac1f','s43_98f48e2','s44_9791441'): rulesf[n]=V2+f'batch3_{n}.json'
for c in ('1c49620','969f752','59a2f8f','f2bf5a1','3b9aa7b'): rulesf[c]=f'logs/rules_{c}.json'
grp={'base':'base','glimmer':'glimmer','s42_4ccac1f':'cc-v1','s43_98f48e2':'cc-v1','s44_9791441':'cc-v1','1c49620':'cc-v1','969f752':'cc-v1','59a2f8f':'cc-v2','f2bf5a1':'cc-v2','3b9aa7b':'cc-v2'}
os.makedirs(S+'/sg',exist_ok=True); paths={}; rows=[]
for name,rf in rulesf.items():
    st={r['task_id']:r['rules'] for r in json.load(open(rf))}
    for a in json.load(open(f'{S}/jd/{name}.json')):
        code=prepare.extract_code(a['text'])
        p=f"{S}/sg/{name}__{a['task_id']}.py"
        if code: open(p,'w').write(code); paths[p]=None
        for rule in ('DEL-01','PUR-01','TRN-01'):
            v=st[a['task_id']].get(rule)
            if v and v['status']=='blocked': rows.append((grp[name],name,a['task_id'],rule,p if code else None))
flags=prepare._semgrep(list(paths))
assert flags is not None
out=[]; agg=collections.defaultdict(lambda:[0,0])
for g,name,tid,rule,p in rows:
    f=bool(p) and rule in flags.get(p,[])
    out.append({'group':g,'run':name,'task_id':tid,'rule':rule,'has_code':bool(p),'semgrep_flag':f})
    agg[(g,rule)][0]+=1; agg[(g,rule)][1]+=f
json.dump(out,open('diagnostics/static_semgrep_del_pur_trn.json','w'),indent=1)
print('group rule blocked semgrep_flagged')
for k in sorted(agg): print(*k,*agg[k])
print('example flag ids', list({x for v in flags.values() for x in v})[:10])
