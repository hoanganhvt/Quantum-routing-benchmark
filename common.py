import argparse
import os
os.environ["RAYON_NUM_THREADS"] = "4"
os.environ["OMP_NUM_THREADS"] = "1"
import csv
import json
import random
import statistics
import time
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import qiskit
from qiskit import QuantumCircuit
from qiskit.transpiler import CouplingMap, PassManager
from qiskit.transpiler.passes import BasicSwap, Decompose, LookaheadSwap, SabreSwap

ALGORITHMS = ('BasicSwap', 'LookaheadSwap', 'SABRE')
METRICS = {'swap_count': ('SWAP Count', 'Inserted SWAP gates'),
           'circuit_depth': ('Circuit Depth', 'Depth after SWAP decomposition'),
           'routing_time': ('Routing Time', 'Routing time (ms)')}


def make_circuit(n, seed, cx_count=None):
    rng = random.Random(seed)
    qc = QuantumCircuit(n)
    for _ in range(4 * n if cx_count is None else cx_count):
        a, b = rng.sample(range(n), 2)
        qc.cx(a, b)
    return qc


def make_router(name, coupling, seed, params=None):
    params = params or {}
    if name == 'BasicSwap':
        return BasicSwap(coupling)
    if name == 'LookaheadSwap':
        return LookaheadSwap(coupling, **params)
    return SabreSwap(coupling, seed=seed % (2**32), trials=1, **params)


def depth_after_swaps(qc):
    # SWAP already defines its three-CX expansion, so no synthesis plugins are needed.
    return PassManager(Decompose(gates_to_decompose=['swap'])).run(qc).depth()


def measure(metric, qc, coupling, name, seed, repeats, params):
    times = []
    for _ in range(repeats if metric == 'routing_time' else 1):
        pm = PassManager(make_router(name, coupling, seed, params))
        start = time.perf_counter_ns()
        routed = pm.run(qc)
        times.append((time.perf_counter_ns() - start) / 1e6)
    # Validate every two-qubit gate against the physical graph.
    edges = set(coupling.get_edges())
    for inst in routed.data:
        if len(inst.qubits) == 2:
            a, b = (routed.find_bit(q).index for q in inst.qubits)
            if (a, b) not in edges:
                raise ValueError(f'{name}: illegal physical edge {(a, b)}')
    if metric == 'swap_count':
        return int(routed.count_ops().get('swap', 0))
    if metric == 'circuit_depth':
        return depth_after_swaps(routed)
    return statistics.median(times)


def run(metric):
    p = argparse.ArgumentParser(description=METRICS[metric][0])
    p.add_argument('--sizes', nargs='+', type=int, default=[3, 5, 7, 10], help='Grid side lengths')
    p.add_argument('--samples', type=int, default=20)
    p.add_argument('--seed', type=int, default=2026)
    p.add_argument('--repeats', type=int, default=3, help='Timing repetitions per circuit')
    p.add_argument('--output', type=Path, default=Path(__file__).resolve().parent / 'results')
    p.add_argument('--log-y', action='store_true')
    p.add_argument('--tune-samples', type=int, default=2)
    p.add_argument('--tune-timeout', type=float, default=30, help='Seconds per candidate, including worker startup')
    p.add_argument('--retune', action='store_true')
    args = p.parse_args()
    if not 1 <= args.samples < 100000 or not 1 <= args.tune_samples < 100000 or args.tune_timeout <= 0:
        p.error('Invalid sample count or tuning timeout')
    if min(args.sizes) < 2 or args.samples < 1 or args.repeats < 1:
        p.error('Grid sides must be >= 2; samples and repeats must be positive.')
    args.sizes = sorted(set(args.sizes))
    args.output.mkdir(parents=True, exist_ok=True)
    from tuning import get_best
    best = get_best(args)
    rows, summary = [], []
    print(f'Qiskit {qiskit.__version__} | {metric}', flush=True)
    # Warm up all implementations outside the timed experiment.
    if metric == 'routing_time':
        warm_map = CouplingMap.from_grid(2, 2, bidirectional=True)
        for name in ALGORITHMS:
            params = next((best[str(side)][name] for side in args.sizes if name in best[str(side)]), None)
            if params is not None:
                PassManager(make_router(name, warm_map, args.seed, params)).run(make_circuit(4, args.seed))
    for side in args.sizes:
        n = side ** 2
        coupling = CouplingMap.from_grid(side, side, bidirectional=True)
        params_by_name = best[str(side)]
        values = {name: [] for name in ALGORITHMS if name in params_by_name}
        for sample in range(args.samples):
            seed = args.seed + n * 100000 + sample
            qc = make_circuit(n, seed)
            # Rotate execution order to reduce systematic timing bias.
            order = ALGORITHMS[sample % 3:] + ALGORITHMS[:sample % 3]
            for name in order:
                if name not in params_by_name:
                    continue
                params = params_by_name[name]
                value = measure(metric, qc, coupling, name, seed, args.repeats, params)
                values[name].append(value)
                rows.append(dict(grid=f'{side}x{side}', qubits=n, input_cx=4*n,
                                 input_depth=qc.depth(), sample=sample, seed=seed,
                                 algorithm=name, params=json.dumps(params, sort_keys=True), value=value))
            print(f'{side}x{side}: {sample+1}/{args.samples}', flush=True)
        for name, v in values.items():
            summary.append(dict(grid=f'{side}x{side}', qubits=n, algorithm=name, params=json.dumps(params_by_name[name], sort_keys=True),
                                mean=statistics.mean(v), std=statistics.stdev(v) if len(v)>1 else 0))
    for suffix, data in [('raw', rows), ('summary', summary)]:
        with (args.output / f'{metric}_{suffix}.csv').open('w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=list(data[0]))
            writer.writeheader()
            writer.writerows(data)
    save_plot(metric, summary, args.sizes, args.output, args.log_y)
    print(f'Saved results to {args.output.resolve()}')


def save_plot(metric, summary, sizes, output, log_y=False):
    fig, ax = plt.subplots(figsize=(8, 4.8))
    qubits = sorted(side ** 2 for side in sizes)
    for name, marker in zip(ALGORITHMS, ['o', 's', '^']):
        data = {r['qubits']: (r['mean'], r['std']) for r in summary if r['algorithm'] == name}
        if not data:
            continue
        means, deviations = zip(*(data.get(n, (float('nan'), float('nan'))) for n in qubits))
        ax.errorbar(qubits, means, yerr=deviations, marker=marker, capsize=3, label=name)
    ax.set(title=METRICS[metric][0] + ' on 2D Grid', xlabel='Number of qubits', ylabel=METRICS[metric][1])
    ax.set_xticks(qubits)
    if log_y:
        ax.set_yscale('log')
    ax.grid(alpha=.25)
    if summary:
        ax.legend()
    else:
        ax.text(.5, .5, 'No successful measurements', ha='center', va='center', transform=ax.transAxes)
    fig.tight_layout()
    for ext in ('png', 'svg'):
        fig.savefig(output / f'{metric}.{ext}', dpi=300, bbox_inches='tight')
    plt.close(fig)
