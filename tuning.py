"""Bounded grid search. Run candidates in killable subprocesses (Windows compatible)."""
import csv
import itertools
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys

GRIDS = {
    'LookaheadSwap': [dict(search_depth=d, search_width=w) for d,w in itertools.product((2,3),(2,3))],
    'SABRE': [dict(heuristic=h) for h in ('basic','lookahead','decay')],
}


def worker(side, name, params, seed, samples):
    from common import make_circuit, make_router, depth_after_swaps, CouplingMap, PassManager
    import time
    n = side**2
    coupling = CouplingMap.from_grid(side, side, bidirectional=True)
    results = []
    for i in range(samples):
        # Negative block is disjoint from the benchmark's positive block.
        s = seed + n*100000 - 1000000000 - i
        qc = make_circuit(n, s)
        pm = PassManager(make_router(name, coupling, s % (2**32), params))
        start = time.perf_counter_ns()
        routed = pm.run(qc)
        ms = (time.perf_counter_ns()-start)/1e6
        edges = set(coupling.get_edges())
        for inst in routed.data:
            if len(inst.qubits)==2 and tuple(routed.find_bit(q).index for q in inst.qubits) not in edges:
                raise ValueError('Illegal routed edge')
        results.append((routed.count_ops().get('swap',0), depth_after_swaps(routed), ms))
    print(json.dumps(dict(zip(('swaps','depth','ms'),map(statistics.mean,zip(*results))))))


def get_best(args):
    import qiskit
    config = dict(version=3,qiskit=qiskit.__version__,sizes=args.sizes,seed=args.seed,samples=args.tune_samples,timeout=args.tune_timeout,grid=GRIDS)
    cache = args.output/'best_params.json'
    if cache.exists() and not args.retune:
        saved = json.loads(cache.read_text(encoding='utf-8'))
        if saved.get('config') == config:
            print('Reusing tuned parameters:',cache,flush=True)
            return saved['best']
    best={}
    log=args.output/'grid_search.csv'
    fields=['grid','algorithm','params','status','swaps','depth','ms','error']
    with log.open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=fields); writer.writeheader()
        for side in args.sizes:
            best[str(side)]={'BasicSwap':{}}
            for name, grid in GRIDS.items():
                valid=[]
                for params in grid:
                    row=dict(grid=side,algorithm=name,params=json.dumps(params,sort_keys=True))
                    print(f'Tuning {side}x{side} {name}: {params}',flush=True)
                    cmd=[sys.executable,str(Path(__file__).resolve()),'worker',str(side),name,json.dumps(params),str(args.seed),str(args.tune_samples)]
                    try:
                        proc=subprocess.run(cmd,capture_output=True,text=True,timeout=args.tune_timeout,check=True,env={**os.environ,'RAYON_NUM_THREADS':'4','OMP_NUM_THREADS':'1'})
                        result=json.loads(proc.stdout.strip().splitlines()[-1]); row.update(result,status='ok')
                        valid.append((result['swaps'],result['depth'],result['ms'],params))
                    except subprocess.TimeoutExpired:
                        row.update(status='timeout',error='Candidate exceeded time budget')
                    except (subprocess.CalledProcessError,ValueError,IndexError) as exc:
                        row.update(status='error',error=str(getattr(exc,'stderr',None) or exc)[-1000:])
                    writer.writerow(row); f.flush()
                if not valid:
                    print(f'Skipping {side}x{side} {name}: no successful candidate. See {log}', flush=True)
                    continue
                best[str(side)][name]=min(valid,key=lambda x:x[:3])[3]
                print('Selected:',best[str(side)][name],flush=True)
    tmp=cache.with_suffix('.tmp'); tmp.write_text(json.dumps(dict(config=config,best=best),indent=2),encoding='utf-8'); tmp.replace(cache)
    return best


if __name__=='__main__':
    if sys.argv[1]=='worker':
        worker(int(sys.argv[2]),sys.argv[3],json.loads(sys.argv[4]),int(sys.argv[5]),int(sys.argv[6]))
