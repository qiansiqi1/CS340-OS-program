# Run the performance benchmark on GitHub

No local Linux installation is required. Open **Actions > ASan performance benchmark > Run workflow**, select `main`, and start the run. The workflow also starts when its YAML, benchmark C source or Python runner changes on main. Documentation-only changes do not start a performance run.

The Ubuntu 24.04 job installs GCC 13 and libasan8, then runs:

```bash
CC=gcc-13 python3 scripts/run_week3_perf.py --output-dir results/performance-ci/benchmark
```

The three conditions are native, ASan with zero quarantine, and ASan with 64 MiB quarantine. Time and memory each have a separate pass with one warmup plus nine measured trials per condition (60 executions total, 27 timing rows and 27 memory rows). The run Summary shows time, memory and binary-size deltas, means, sample standard deviations and ratios. A green performance job confirms that this runner completed and produced the eight expected benchmark evidence files; it is not a detector-coverage verdict.

Download `asan-perf-<source SHA>-<run ID>-<attempt>` under Artifacts within 30 days. Contents:

| Path | Meaning |
| --- | --- |
| `benchmark/raw.csv` | 27 measured timings: nine per condition |
| `benchmark/summary.csv` | Mean, sample SD, ratio and slowdown |
| `benchmark/execution.log` | 30 executions including warmups, order, exits and output |
| `benchmark/memory_raw.csv` | 27 measured memory samples: VmPeak, VmHWM and VmStk in KiB |
| `benchmark/memory_summary.csv` | Mean, sample SD, increase in KiB, ratio and percent for each metric |
| `benchmark/memory_execution.log` | 30 separate memory executions including warmups and raw status fields |
| `benchmark/binary_size.csv` | Native/ASan executable bytes, deltas, ratios and hashes, with debug data and stripped |
| `benchmark/environment.txt` | Source revision/status, hashes, flags, CPU, memory and runtime identity |
| `workflow-environment.txt` | Actions URL/attempt, runner image and installed package versions |
| `setup.log`, `runner.log` | Installation and runner console output, useful on failure |

Partial evidence is uploaded even if a step fails; missing CSVs or a failed job are not a completed benchmark. Inspect raw logs before preserving a new evidence batch. Keep the source SHA and run URL with it, and never overwrite historical Week 3 evidence.

This uses modern Ubuntu GCC 13, whereas historical Week 3 measurements used GCC 14.2. Shared hosted hardware, package versions and image contents can change. Compare conditions within a run and describe between-run differences rather than attributing them to quarantine or code alone. The extended runner now collects memory and binary size; no verified extended batch is archived yet. Historical timing-only artifacts do not contain the new metrics. The original SPEC CPU2006 aggregate is not reproduced by this microbenchmark.

## First successful execution

[Run 46113854580](https://github.com/qiansiqi1/CS340-OS-program/actions/runs/46113854580) completed successfully for source `69ec605f15add83115506b983d436484371b24e9`. Artifact: `asan-perf-69ec605f15add83115506b983d436484371b24e9-46113854580-1`. This verifies hosted execution and artifact publication; inspect the downloaded raw evidence before reporting its measured values.

## Inspected result batch

The user-supplied artifact for [run 46114837908](https://github.com/qiansiqi1/CS340-OS-program/actions/runs/46114837908), source `fb54e2b2d2f0d6adadc62450f35853aa3e0e83fc`, is independently checked and [archived](../evidence/performance/46114837908-attempt1/). See [Claim 2](claim2.md) for its measured results and limitations; the earlier first-run link above remains an execution milestone.

## Paper metrics and the extension

The paper's Section 4, Table 1 uses **VmPeak**, read from `/proc/self/status` at termination, and reports 3.37x average memory usage. This is peak virtual address space, not peak resident physical memory. Table 2 uses **VmStk**, the stack mapping size at the end (not lifetime peak stack use). Section 4 also reports binary-size growth of 1.5x–3.2x, averaging 2.5x. These are paper results, not predictions for this allocation microbenchmark.

The resource pass calls the same binary with `--resource-metrics`. After the allocations and frees, before `main` returns, it reports VmPeak, **VmHWM** (peak RSS) and VmStk. Linux's `kB` fields are reported as **KiB**, 1024 bytes; divide by 1024 for MiB. High-water marks remain available after free. Reading and printing the status uses a small stdio observer whose costs are included; reporting code is present in both builds. Ordinary timing executions do not enable this reporting. The source hash has changed, so new times must form a new batch.

Modern 64-bit ASan reserves enormous virtual shadow address ranges. A huge VmPeak does not mean it physically consumed that much RAM, and its ratio must not be called an RSS ratio. Keep VmPeak for the paper connection, use VmHWM for physical residency, and do not compare either microbenchmark ratio directly with the paper's SPEC aggregate. The workload still allocates all million blocks before freeing them and only writes each block's endpoints; it is not a complete memory-bandwidth or UAF test.

For executable size, both builds use the same `-O2 -g -fno-pie -no-pie` flags; ASan adds its sanitizer flag. `with_debug` measures the full ELF file including debug data; `stripped` measures a separate `strip --strip-all` copy. The timed binaries are never stripped in place. q0 and q64 use the same ASan binary, so they cannot have different executable sizes. `file_bytes` is logical file length, not filesystem allocated blocks or disk I/O. Dynamically linked libraries are excluded from both executable sizes; `environment.txt` separately records libasan's resolved identity, hash and file bytes. This is not the size of a complete application deployment.

For each metric, `delta = ASan - native`, `ratio = ASan / native`, and `increase_pct = (ratio - 1) * 100`. Memory summaries use the corresponding native memory baseline, not native time. File sizes are build properties and do not receive a fabricated n=9 or standard deviation. Missing/malformed memory fields or failed executions fail the run; partial raw evidence remains for diagnosis.
