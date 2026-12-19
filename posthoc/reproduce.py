# Copyright 2026 Zhixuan Ma and Zhengwei Shen
# SPDX-License-Identifier: Apache-2.0
"""Offline reproduction from the unchanged Zenodo result archives. Python 3.12."""
from pathlib import Path
import argparse, subprocess,sys,zipfile,hashlib,json
here=Path(__file__).resolve().parent
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('archives',type=Path)
p.add_argument('work',type=Path)
p.add_argument('--part',choices=['frequency','pairs','random','all'],default='all')
a=p.parse_args()
work=a.work.resolve()
work.mkdir(exist_ok=True,parents=True)
def call(script,*args):
    subprocess.run([sys.executable,'-B',here/(script+'.py'),*args],check=True)
def check(filename):
    def same(x,y):
        if type(x) is not type(y): return False
        if isinstance(x,dict): return x.keys()==y.keys() and all(same(x[k],y[k]) for k in x)
        if isinstance(x,list): return len(x)==len(y) and all(same(u,v) for u,v in zip(x,y))
        if filename=='random_lists_posthoc_out.json' and isinstance(x,float): return abs(x-y)<=1e-12
        return x==y
    if not same(json.loads((here/filename).read_text()),json.loads((work/filename).read_text())):
        raise ValueError('Different result: '+filename)
    print('Matched',filename,flush=True)
def arc(stem):
    f=a.archives/(stem+'_results.zip')
    rows=json.loads((here.parent/'RESULTS.json').read_text())
    ref=next(r for r in rows if r['archive']==f.name)
    with f.open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=ref['sha256']:
            raise ValueError(f)
    return f
if a.part in ('frequency','all'):
    codes=[]
    for n,stem,tag in [(65,'strict_reexecution_fix1','exp65_fix1'),(66,'intermediate_roots_fix1','exp66_fix1'),(67,'model_candidates','exp67'),(74,'reprover_beam_candidates_fix1','exp74_fix1')]:
        code=f'experiment{n}_{stem}'
        codes.extend([f'--code{n}',here.parent/'source_packages'/code])
        call('reduce_rows_posthoc',arc(code),f'artifacts/v{n}/{stem}/',work/f'reduced_{tag}.jsonl.gz')
    out='posthoc_stricter_frequency_results.json'
    call('posthoc_stricter_frequency','--reduced',work,'--archived',here/'archived',*codes[:6],'--out',work/out)
    check(out)
    neural='posthoc_neural_procedure_results.json'
    call('posthoc_neural_procedure','--reduced67',work,'--reduced74',work,'--archived',here/'archived','--stricter',work/out,*codes,'--out',work/neural)
    check(neural)
if a.part in ('random','all'):
    out='random_lists_posthoc_out.json'
    call('random_lists_posthoc','--exp65',arc('experiment65_strict_reexecution_fix1'),'--out',work/out)
    check(out)
if a.part in ('pairs','all'):
    z=arc('experiment69_key_continuation_fix1')
    with zipfile.ZipFile(z) as source:
        source.extractall(work/'exp69')
    out='exp69_posthoc_classification.json'
    call('exp69_posthoc_classification','--results',work/'exp69','--out',work/out)
    check(out)
    call('exp69_clustered_posthoc',z,work/'exp69_clustered.json')
    check('exp69_clustered.json')
