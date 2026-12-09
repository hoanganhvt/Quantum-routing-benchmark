"""Tune and benchmark independent rounds, from the largest grid to the smallest."""
import argparse
import csv
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from common import ALGORITHMS, METRICS, CouplingMap, make_circuit, measure, save_plot
from tuning import get_best


def worker(metric, side, name, params, seed, samples, cx_count=None):
    n = side ** 2
    coupling = CouplingMap.from_grid(side, side, bidirectional=True)
    values = []
    for sample in range(samples):
        sample_seed = seed + n * 100000 + sample
        qc = make_circuit(n, sample_seed, cx_count)
        values.append(measure(metric, qc, coupling, name, sample_seed, 3, params))
    print(json.dumps(dict(mean=statistics.mean(values), std=statistics.stdev(values) if samples > 1 else 0)))


def run_batch(metric, side, name, params, seed, samples, timeout, cx_count=None):
    cmd = [sys.executable, str(Path(__file__).resolve()), '_worker', metric,
           str(side), name, json.dumps(params), str(seed), str(samples)]
    if cx_count is not None:
        cmd.append(str(cx_count))
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=True)
        return dict(status='ok', **json.loads(proc.stdout.strip().splitlines()[-1]))
    except subprocess.TimeoutExpired:
        return dict(status='timeout', error=f'Measurement batch exceeded {timeout:g} seconds')
    except (subprocess.CalledProcessError, ValueError, IndexError) as exc:
        return dict(status='error', error=str(getattr(exc, 'stderr', None) or exc)[-1000:])


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sizes', type=int, nargs='+', default=[10, 7, 5, 3], help='Grid side lengths')
    parser.add_argument('--rounds', type=int, default=10)
    parser.add_argument('--samples', type=int, default=20, help='Benchmark circuits per grid and round')
    parser.add_argument('--tune-samples', type=int, default=2)
    parser.add_argument('--seed', type=int, default=2026)
    parser.add_argument('--timeout', type=float, default=30, help='Seconds per tuning candidate or measurement batch')
    parser.add_argument('--output', type=Path, default=Path(__file__).resolve().parent / 'final')
    args = parser.parse_args()
    if min(args.sizes) < 2 or args.rounds < 1 or not 1 <= args.samples < 100000 or not 1 <= args.tune_samples < 100000:
        parser.error('Grid sides must be >= 2, rounds positive, and sample counts between 1 and 99999.')
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error('Timeout must be finite and positive.')
    sizes = sorted(set(args.sizes), reverse=True)
    # Leave space for both the tuning and benchmark seed ranges within each round.
    seed_stride = 1_000_000_000 + (sizes[0] ** 2 + 1) * 100_000
    args.output.mkdir(parents=True, exist_ok=True)
    result = args.output / 'final_result.csv'
    fields = ['round', 'seed', 'grid', 'qubits', 'input_cx', 'algorithm', 'params',
              'metric', 'samples', 'status', 'mean', 'std', 'error']
    scores = {}
    with TemporaryDirectory() as tuning_dir, result.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for trial in range(1, args.rounds + 1):
            seed = args.seed + (trial - 1) * seed_stride
            for side in sizes:
                grid = f'{side}x{side}'
                n = side ** 2
                print(f'Round {trial}/{args.rounds} | {grid}', flush=True)
                tuning = SimpleNamespace(sizes=[side], seed=seed, tune_samples=args.tune_samples,
                                         tune_timeout=args.timeout, output=Path(tuning_dir), retune=True)
                best = get_best(tuning)[str(side)]
                for name in ALGORITHMS:
                    params = best.get(name)
                    for metric in METRICS:
                        if params is None:
                            outcome = dict(status='skipped', error='No successful tuning candidate')
                        else:
                            outcome = run_batch(metric, side, name, params, seed, args.samples, args.timeout)
                        writer.writerow(dict(round=trial, seed=seed, grid=grid, qubits=n, input_cx=4*n,
                                             algorithm=name, params=json.dumps(params, sort_keys=True) if params is not None else '',
                                             metric=metric, samples=args.samples, **outcome))
                        stream.flush()
                        if outcome['status'] == 'ok':
                            scores.setdefault((metric, n, name), []).append(outcome['mean'])
                        elif params is not None:
                            print(f'{grid} {name} {metric}: {outcome["status"]}', flush=True)

    for metric in METRICS:
        summary = [dict(qubits=n, algorithm=name, mean=statistics.mean(values),
                        std=statistics.stdev(values) if len(values) > 1 else 0)
                   for (key, n, name), values in scores.items() if key == metric]
        save_plot(metric, summary, sizes, args.output)
    print(f'Saved results to {result.resolve()}', flush=True)


if __name__ == '__main__':
    if sys.argv[1:2] == ['_worker']:
        _, _, metric, side, name, params, seed, samples, *cx_count = sys.argv
        worker(metric, int(side), name, json.loads(params), int(seed), int(samples), *map(int, cx_count))
    else:
        run()
