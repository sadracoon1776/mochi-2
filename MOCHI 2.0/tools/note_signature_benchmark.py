"""Matched note-signature and full-retrieval CPU benchmark.

Uses synthetic records only, verifies the exact prior Git blob, and never
persists a retrieval cache. A shallow checkout can supply --baseline-file.
Run: python tools/note_signature_benchmark.py
"""
import argparse,sys,time,types,random,statistics,tempfile,hashlib,subprocess
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from mochi import consolidation as new
from mochi.core import MemoryStore,atomic_json_write
BLOB='3c79776093168aeda652254713ff8e8155cd47ea'
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--baseline-file',type=Path)
args=parser.parse_args()
src=args.baseline_file.read_bytes() if args.baseline_file else subprocess.check_output(['git','-C',str(ROOT),'show',BLOB])
if hashlib.sha1(b'blob '+str(len(src)).encode()+b'\0'+src).hexdigest()!=BLOB:
    raise SystemExit('Baseline source does not match the pinned Git blob')
old=types.ModuleType('mochi.baseline');old.__package__='mochi';sys.modules[old.__name__]=old
exec(compile(src,'<verified baseline blob>','exec'),old.__dict__)
rng=random.Random(7120091)
scopes=['at home','at school','at work','on weekdays','on weekend','in the morning','in the afternoon','in the evening','at night','outside','on weekends']
things=['my keys','my notebook','the bag','the red mug','my secret key','my blue wallet','the violin','my desk']
places=['the shelf','the box','the bowl','the desk','the garage','my backpack','the kitchen','the shelf today','the cabinet or drawer']
phrases=[]
for i in range(12000):
    scope=rng.choice(scopes);o=rng.choice(things);p=rng.choice(places);verb=rng.choice(['keep','store','left','put','placed','leave','work'])
    a=rng.choice(['I like astronomy','I really enjoy violin','I’m fond of chess','I dislike rain','I do not like apples','Pine is the capital of Testland','The capital of Sampleland is Oak','My favorite fruit is pear','Pear is my favourite fruit','My keys are in the drawer','I worked at a cafe, but I changed jobs on 2024-02-29 and now I work at a shop','I used to work in an office, but in 2020 I started working in a shop and still work there','I worked at a cafe, but I changed jobs on 2023-02-29 and now I work at a shop',f'{scope}, I {verb} {o} in {p}',f'I {verb} {o} on {p} {scope}',f'I {verb} {o} at {p}',f'Synthetic item {i}: {o} {p}',f'I really like {p}','' , 'I really\nlike chess'])
    a=rng.choice([a,a.upper(),a.title(),a.replace(' ','\t'),a.replace(' ','\n'),a+'?',a+'.', '  '+a+'!!  ',a+' because I said so', a+('x'*140)])
    phrases.append(a)
funcs=['note_signature','scoped_storage_note','placement_note','work_transition_note','explicit_interest_target']
for name in funcs:
    for phrase in phrases:
        a=getattr(old,name)(phrase);b=getattr(new,name)(phrase)
        assert a==b,(name,repr(phrase),a,b)
print('exact public projections',len(phrases)*len(funcs),flush=True)
def timings(fn,rounds=5):
    out={'old':[],'new':[]}
    for _ in range(rounds):
        mods=[('old',old),('new',new)];rng.shuffle(mods)
        for k,m in mods:
            t=time.process_time_ns();fn(m);out[k].append((time.process_time_ns()-t)/1e6)
    return {k:round(statistics.median(v),3) for k,v in out.items()}
print('note parser CPU ms',timings(lambda m:[m.note_signature(p) for p in phrases]),flush=True)
qs=['What is the capital of Sampleland?','what colour is a pear?','where do I keep my keys?','at home, where do I keep my keys?','workflow','my favorite fruit','astronomy','notebook','cedar','not like apples','where do I work?','what does oak mean?','the and so','I worked at a cafe','unknown']
def rows(n):
    return [dict(memory_id=f'm{i}',agent_id='other' if i%17==0 else 'owner',category='superseded' if i%31==0 else 'lesson' if i%9==0 else 'note', trust='untrusted' if i%11==0 else 'local', content=rng.choice(phrases) if i%9 else rng.choice(['Define oak = tree','What color is a pear? = green','What color is a pear? = yellow',' = blank','Define oak = ']),source='fixture',tags=[rng.choice(['work','home','procedure','life'])],created_at=f'2026-12-31T00:00:{i%60:02}Z') for i in range(n)]
def project(result):
    return [(c.concept_id,c.method,c.records,r) for c,r in result]
for n in (100,500,2500):
    data=rows(n)
    with tempfile.TemporaryDirectory() as td:
        st=MemoryStore(Path(td)/'memory.json');atomic_json_write(st.path,data);before=st.path.read_bytes()
        old.ranked(st,"owner","astronomy"); files_before={str(p.relative_to(td)):hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(td).rglob("*") if p.is_file()}
        for subset in (None,data,[r for r in data if 'keys' not in r['content']]):
            for q in qs:
                assert project(old.ranked(st,'owner',q,records=subset))==project(new.ranked(st,'owner',q,records=subset)),(n,q)
        with patch.object(old,'statement_normalized',wraps=old.statement_normalized) as o, patch.object(new,'statement_normalized',wraps=new.statement_normalized) as v:
            old.ranked(st,'owner','astronomy');new.ranked(st,'owner','astronomy')
            print('normalizations',n,o.call_count,v.call_count,flush=True)
        res=timings(lambda m:[m.ranked(st,'owner',q) for q in qs],rounds=5)
        print('full retrieval CPU ms per lookup',n,{k:round(v/len(qs),4) for k,v in res.items()}, 'exact=45',flush=True)
        assert st.path.read_bytes()==before
        assert files_before=={str(p.relative_to(td)):hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(td).rglob('*') if p.is_file()}
