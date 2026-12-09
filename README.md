# Qubit Routing Benchmark

This project benchmarks BasicSwap, LookaheadSwap, and SABRE (Qiskit's `SabreSwap`) on bidirectional square grids. A routing pass inserts SWAP gates so that CX gates can run between adjacent physical qubits. The benchmark measures how many SWAPs each pass adds, how deep the routed circuit becomes, and how long routing takes. It runs on a CPU and requires no quantum device or simulator.

## Table of Contents

- [Setup](#setup)
- [How to Run](#how-to-run)
- [Runtime Limits](#runtime-limits)
- [Test Design](#test-design)
- [Results](#results)

## Setup

With Python 3.12 installed, run these commands from the project directory in PowerShell.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## How to Run

**Quick check** on one circuit with one tuning circuit per candidate.

```powershell
.\.venv\Scripts\python.exe run_final.py --rounds 1 --sizes 3 --samples 1 --tune-samples 1 --timeout 5 --output local_runs/smoke
```

**Full experiment** with 10 rounds, four grid sizes, and 20 benchmark circuits per grid and round.

```powershell
.\.venv\Scripts\python.exe run_final.py --output local_runs/full
```

The full runner writes `final_result.csv` and one PNG and SVG plot per metric to the output directory. Without `--output`, it writes to `final/` and replaces the existing CSV. Use `--timeout 60` to match the saved experiment's measurement timeout.

**Run individual metrics** on the same inputs by using the same flags for all three scripts.

```powershell
.\.venv\Scripts\python.exe test_swap_count.py --sizes 3 --samples 2 --output local_runs/metrics
.\.venv\Scripts\python.exe test_circuit_depth.py --sizes 3 --samples 2 --output local_runs/metrics
.\.venv\Scripts\python.exe test_routing_time.py --sizes 3 --samples 2 --output local_runs/metrics
```

These benchmark scripts write raw and summary CSVs and PNG and SVG plots. They share a tuning cache when the settings match. Use `--retune` to rebuild it, or `--log-y` for a logarithmic vertical axis. The scripts default to `results/` when `--output` is omitted.

**Run the shorter LookaheadSwap follow-up** using the output from the full runner or the quick check. Set `--input` to the CSV produced by that run.

```powershell
.\.venv\Scripts\python.exe run_lookahead.py --input local_runs/full/final_result.csv
```

The follow-up uses a fixed search depth and width of 4, caps each circuit at 20 CX gates, and writes `lookahead_result_cx20.csv` next to the input. It keeps the input's grids, seeds, sample counts, and metrics. The shorter circuits form a separate workload.

## Runtime Limits

**LookaheadSwap hit the time limit, so a complete grid search was infeasible within the budget.** The saved main experiment found no usable tuning candidate on 5×5, 7×7, or 10×10. On 3×3, tuning selected configurations, but all nine measurement batches hit the 60-second cap.

| Entry point | Default limit | Scope |
| --- | ---: | --- |
| `run_final.py --timeout` | 30 seconds | Each tuning candidate or measurement batch |
| `test_*.py --tune-timeout` | 30 seconds | Each tuning candidate. Held-out benchmark runs have no timeout. |
| `run_lookahead.py --timeout` | 60 seconds | Each measurement batch |

A measurement batch covers one algorithm, grid, round, and metric across all its benchmark circuits. The timeout applies to the worker subprocess. The main runner can launch up to 16 workers sequentially per grid and round (seven tuning candidates and nine measurement batches). At the defaults, that is up to **5 hours 20 minutes of worker timeout budget**, or **10 hours 40 minutes** with `--timeout 60`. Process-launch overhead, CSV output, and plotting add time outside that budget. The LookaheadSwap follow-up has 108 minutes of worker timeout budget when replaying the 108-row saved CSV (36 LookaheadSwap batches × 60 seconds).

## Test Design

![Benchmark workflow from seeded circuit generation through independent tuning and held-out measurement](multimedia/benchmark-design.png)

1. **Topology and workload.** Each grid has 3, 5, 7, or 10 qubits per side, for 9, 25, 49, or 100 total qubits. A circuit on *N* qubits contains *4N* CX gates. A seeded generator draws an ordered pair of distinct qubits independently for each gate, so pairs can recur and gates can start out nonlocal.
2. **Paired inputs.** Each round and grid uses the same 20 benchmark circuits for every algorithm and metric. Rounds use distinct seed ranges, with separate seeds for tuning and benchmarking. Each candidate sees the same two tuning circuits by default.
3. **Routing and validation.** The benchmark runs only the routing pass with the identity initial mapping. It checks that every two-qubit gate in the routed circuit lies on a physical grid edge. No other transpiler optimization is run. The test checks connectivity and records metrics. It does not check circuit equivalence.
4. **Parameter selection.** BasicSwap is the untuned baseline. The tuning code tries every pair of LookaheadSwap search depths and widths in `{2, 3}`, plus the three SABRE heuristics `basic`, `lookahead`, and `decay`. SABRE uses one seeded trial per routing call. Among successful candidates, selection minimizes mean SWAP count, then mean decomposed depth, then mean routing time. Each selected configuration is reused across all three metrics for that grid and round.
5. **Measurements.** SWAP count is measured before decomposition. Circuit depth is measured after expanding each SWAP into three CX gates. Routing time is wall-clock time for `PassManager.run`, including circuit/DAG conversion. Circuit generation, routing-pass construction, edge validation, tuning, and plotting are outside that timer. For each circuit, the runtime statistic is the median of three routing calls.
6. **Aggregation.** Each successful batch records the mean and sample standard deviation across its circuits. The full-run plots show the mean and sample standard deviation across successful round means. Timed-out and skipped batches remain visible in the CSV and are excluded from metric averages.

## Results

The saved [benchmark CSV](final/final_result.csv) contains three complete rounds and 108 batch rows. The [aggregated JSON](final/final_result.json) records a fourth planned round as missing. BasicSwap and SABRE each completed all 36 of their batches. LookaheadSwap had 27 batches skipped after tuning yielded no usable candidate and nine measurement batches that timed out.

![Mean SWAP count, decomposed circuit depth, and routing time by grid for BasicSwap and SABRE, with standard deviations across three rounds](multimedia/routing-results.png)

| Grid | BasicSwap SWAPs | SABRE SWAPs | BasicSwap depth | SABRE depth | BasicSwap time (ms) | SABRE time (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 3×3 | 34.70 | 21.45 | 100.45 | 62.65 | 0.847 | 0.254 |
| 5×5 | 228.97 | 141.92 | 410.07 | 194.10 | 4.756 | 0.545 |
| 7×7 | 705.45 | 458.35 | 1037.75 | 393.95 | 16.539 | 1.156 |
| 10×10 | 2245.73 | 1488.55 | 2788.47 | 935.42 | 60.225 | 2.768 |

SABRE had lower mean SWAP count, circuit depth, and routing time on every tested grid. On 10×10, it used about 34% fewer SWAPs, produced 66% less depth, and routed about 22 times as fast as BasicSwap. These results describe the saved random-CX workload and selected configurations. Runtime depends on the machine and software versions.

The [shorter LookaheadSwap output](final/lookahead_result_cx20.csv) contains only a header, so the repository has no measurements from that follow-up.
