"""Rerun LookaheadSwap with one fixed configuration on shorter benchmark circuits."""
import argparse
import csv
import json
import math
from pathlib import Path

from run_final import run_batch


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=Path(__file__).resolve().parent / 'final' / 'final_result.csv')
    parser.add_argument('--search-depth', type=int, default=4)
    parser.add_argument('--search-width', type=int, default=4)
    parser.add_argument('--max-cx', type=int, default=20, help='Maximum CX gates per circuit (default: 20)')
    parser.add_argument('--timeout', type=float, default=60, help='Seconds per measurement batch')
    args = parser.parse_args()
    if args.search_depth < 1 or args.search_width < 1:
        parser.error('Search depth and width must be positive.')
    if args.max_cx < 1:
        parser.error('Maximum CX gates must be positive.')
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error('Timeout must be finite and positive.')
    if not args.input.is_file():
        parser.error(f'Benchmark CSV not found: {args.input}')

    output = args.input.with_name(f'lookahead_result_cx{args.max_cx}.csv')
    if output.resolve() == args.input.resolve():
        parser.error('Input must be the original benchmark CSV.')
    name = 'LookaheadSwap'
    with args.input.open(newline='', encoding='utf-8-sig') as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames
        rows = [row for row in reader if row.get('algorithm') == name]
    if not rows:
        parser.error(f'No LookaheadSwap rows found in {args.input}')

    params = dict(search_depth=args.search_depth, search_width=args.search_width)
    with output.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        stream.flush()
        for row in rows:
            side = math.isqrt(int(row['qubits']))
            cx_count = min(int(row['input_cx']), args.max_cx)
            print(f'Round {row["round"]} | {row["grid"]} | {row["metric"]} | {cx_count} CX | {params}', flush=True)
            outcome = run_batch(row['metric'], side, name, params, int(row['seed']), int(row['samples']),
                                args.timeout, cx_count=cx_count)
            row.update(input_cx=cx_count, params=json.dumps(params, sort_keys=True), mean='', std='', error='')
            row.update(outcome)
            writer.writerow(row)
            stream.flush()
            print(outcome['status'], flush=True)
    print(f'Saved results to {output.resolve()}', flush=True)


if __name__ == '__main__':
    run()
