#!/usr/bin/env python3
"""Measure ASan runtime, process memory and binary-size overhead on Linux."""
import argparse
import csv
import hashlib
import os
from pathlib import Path
import platform
import shlex
import shutil
import statistics
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "perf_bench/perf_micro.c"
VARIANTS = ("native", "asan_q0", "asan_q64")
RUNS = 9


def capture(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


MEMORY_FIELDS = ("VmPeak", "VmHWM", "VmStk")


def parse_memory(stdout):
    """Linux status reports kB; these values are KiB (1024 bytes)."""
    values = {}
    for line in stdout.splitlines():
        key, separator, rest = line.partition(":")
        if separator and key in MEMORY_FIELDS:
            parts = rest.split()
            if (key in values or len(parts) != 2 or parts[1] != "kB"
                    or not parts[0].isdigit() or int(parts[0]) <= 0):
                raise ValueError(f"Invalid memory metric: {line!r}")
            values[key] = int(parts[0])
    if set(values) != set(MEMORY_FIELDS):
        raise ValueError(f"Missing memory fields in output: {stdout!r}")
    return values


def measure_resources(output, binaries, environment, settings):
    # Same builds as timing, but a separate pass enables end-of-process reporting.
    # Never merge these executions into the wall-time samples.
    memory_rows = []
    with (output / "memory_raw.csv").open("w", newline="", encoding="utf-8") as raw, \
            (output / "memory_execution.log").open("w", encoding="utf-8") as log:
        writer = csv.writer(raw)
        writer.writerow(("trial", "position", "variant", "vm_peak_kib",
                         "peak_rss_kib", "vm_stack_kib"))
        for trial in range(RUNS + 1):
            shift = max(trial - 1, 0) % len(VARIANTS)
            for position, variant in enumerate(VARIANTS[shift:] + VARIANTS[:shift], 1):
                env = environment.copy()
                binary = binaries["native" if variant == "native" else "asan"]
                if variant != "native":
                    env["ASAN_OPTIONS"] = settings + ":quarantine_size_mb=" + variant.removeprefix("asan_q")
                completed = subprocess.run([binary, "--resource-metrics"], env=env,
                                           capture_output=True, text=True)
                log.write(f"trial={trial} position={position} variant={variant} "
                          f"exit={completed.returncode}\n")
                log.write(completed.stdout + completed.stderr)
                log.flush()
                completed.check_returncode()
                values = parse_memory(completed.stdout)
                if trial:
                    row = (trial, position, variant, *(values[key] for key in MEMORY_FIELDS))
                    memory_rows.append(row)
                    writer.writerow(row)
                    raw.flush()
    with (output / "memory_summary.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(("variant", "metric", "n", "mean_kib", "sample_sd_kib",
                         "delta_to_native_kib", "ratio_to_native", "increase_pct"))
        for index, metric in enumerate(("vm_peak", "peak_rss", "vm_stack"), 3):
            baseline = statistics.mean(row[index] for row in memory_rows if row[2] == "native")
            for variant in VARIANTS:
                values = [row[index] for row in memory_rows if row[2] == variant]
                mean = statistics.mean(values)
                writer.writerow((variant, metric, len(values), f"{mean:.6f}",
                                 f"{statistics.stdev(values):.6f}", f"{mean-baseline:.6f}",
                                 f"{mean/baseline:.6f}", f"{100*(mean/baseline-1):.4f}"))
    # Size is a deterministic property of these builds, not nine timing samples.
    # Shared libraries (including libasan) are recorded separately, not charged
    # as if the full library were copied into every executable.
    with (output / "binary_size.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(("build", "file_kind", "file_bytes", "delta_to_native_bytes",
                         "ratio_to_native", "increase_pct", "sha256"))
        for kind in ("with_debug", "stripped"):
            measured = {}
            for name, binary in binaries.items():
                target = binary
                if kind == "stripped":
                    target = binary.with_name(binary.name + ".stripped")
                    subprocess.run(["strip", "--strip-all", "-o", str(target), str(binary)], check=True)
                measured[name] = target
            baseline = measured["native"].stat().st_size
            for name, binary in measured.items():
                size = binary.stat().st_size
                writer.writerow((name, kind, size, size-baseline, f"{size/baseline:.6f}",
                                 f"{100*(size/baseline-1):.4f}", hashlib.sha256(binary.read_bytes()).hexdigest()))


def write_timing_summary(output, rows):
    with (output / "raw.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("trial", "position", "variant", "elapsed_seconds"))
        writer.writerows(rows)
    report = ["variant,n,mean_seconds,sample_sd_seconds,ratio_to_native,slowdown_pct"]
    elapsed = {variant: [float(row[3]) for row in rows if row[2] == variant]
               for variant in VARIANTS}
    baseline = statistics.mean(elapsed["native"])
    for variant, values in elapsed.items():
        mean = statistics.mean(values)
        ratio = mean / baseline
        report.append(f"{variant},{len(values)},{mean:.9f},{statistics.stdev(values):.9f},"
                      f"{ratio:.6f},{100 * (ratio - 1):.4f}")
    report.append("")
    (output / "summary.csv").write_text("\n".join(report))
    print("\n".join(report))


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path,
                        help="New evidence directory; relative paths use the repository root")
    args = parser.parse_args()
    if platform.system() != "Linux":
        parser.error("This benchmark requires Linux with GCC/libasan. Git Bash on Windows is insufficient.")
    compiler = os.environ.get("CC", "gcc")
    for command in (compiler, "git", "ldd", "strip"):
        if shutil.which(command) is None:
            parser.error(f"Missing required tool: {command}")
    runtime = Path(capture(compiler, "-print-file-name=libasan.so")).resolve()
    if not runtime.is_file():
        parser.error("GCC libasan.so was not found; use GCC with its ASan runtime installed.")
    if args.output_dir is None:
        parent = ROOT / "results"
        parent.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        output = Path(tempfile.mkdtemp(prefix=f"week3-{stamp}-", dir=parent))
    else:
        output = args.output_dir
        if not output.is_absolute():
            output = ROOT / output
        try:
            output.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            parser.error(f"Output directory already exists: {output}. Choose a new path.")
    print(f"Evidence directory: {output}", flush=True)
    settings = "detect_leaks=0:malloc_context_size=1:halt_on_error=1"
    environment = os.environ.copy()
    # Avoid inheriting options that would silently change the experiment.
    for variable in ("ASAN_OPTIONS", "LSAN_OPTIONS", "LD_PRELOAD"):
        environment.pop(variable, None)
    metadata = [
        "utc=" + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_commit=" + capture("git", "rev-parse", "HEAD"),
        "source_status=" + repr(capture("git", "status", "--short")),
        "merge_head=" + (capture("git", "rev-parse", "MERGE_HEAD")
                         if (ROOT / ".git" / "MERGE_HEAD").is_file() else "none"),
        "benchmark_sha256=" + hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
        "runner_sha256=" + hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "os=" + platform.platform(),
        "compiler=" + capture(compiler, "--version").splitlines()[0],
        "libc=" + " ".join(platform.libc_ver()),
        "cpu=" + next(line.split(":", 1)[1].strip()
                      for line in Path("/proc/cpuinfo").read_text().splitlines()
                      if line.startswith("model name")),
        "cpu_affinity_count=" + str(len(os.sched_getaffinity(0))),
        "memory=" + Path("/proc/meminfo").read_text().splitlines()[0],
        "cgroup_memory_max=" + (Path("/sys/fs/cgroup/memory.max").read_text().strip() if Path("/sys/fs/cgroup/memory.max").is_file() else "unavailable"),
        f"repetitions={RUNS}; warmup=one per variant; clock=perf_counter_ns",
        f"ASAN_OPTIONS={settings}:quarantine_size_mb={{0,64}}",
        "memory_method=/proc/self/status after workload and frees, before return; separate pass",
        "memory_units=KiB; VmPeak=peak virtual; VmHWM=peak resident; VmStk=current stack mapping",
        "memory_observer=stdio status reader is included in these process metrics",
        f"memory_repetitions={RUNS}; warmup=one per variant; rotating order",
        "binary_size_method=ELF file bytes both with -g debug data and strip --strip-all; dynamic libraries excluded",
        "strip=" + capture("strip", "--version").splitlines()[0],
    ]
    (output / "environment.txt").write_text("\n".join(metadata) + "\n", encoding="utf-8")
    rows = []
    with tempfile.TemporaryDirectory() as temporary:
        binaries = {}
        for variant in ("native", "asan"):
            binary = Path(temporary) / variant
            flags = ["-O2", "-g", "-fno-pie", "-no-pie"]
            if variant == "asan":
                flags.append("-fsanitize=address")
            command = [compiler, *flags, str(SOURCE.relative_to(ROOT)), "-o", str(binary)]
            subprocess.run(command, cwd=ROOT, check=True)
            metadata.append("build_" + variant + "=" + shlex.join(
                command[:-1] + ["<temporary>/" + variant]))
            binaries[variant] = binary
        metadata.append("asan_runtime=" + next(
            line.strip() for line in capture("ldd", str(binaries["asan"])).splitlines()
            if "libasan" in line))
        metadata.append("asan_runtime_sha256=" + hashlib.sha256(runtime.read_bytes()).hexdigest())
        metadata.append("asan_shared_library_bytes=" + str(runtime.stat().st_size))
        (output / "environment.txt").write_text("\n".join(metadata) + "\n", encoding="utf-8")
        with (output / "execution.log").open("w") as log:
            for trial in range(RUNS + 1):
                shift = max(trial - 1, 0) % len(VARIANTS)
                for position, variant in enumerate(VARIANTS[shift:] + VARIANTS[:shift], 1):
                    env = environment.copy()
                    binary = binaries["native"]
                    if variant != "native":
                        binary = binaries["asan"]
                        size = variant.removeprefix("asan_q")
                        env["ASAN_OPTIONS"] = settings + ":quarantine_size_mb=" + size
                    started = time.perf_counter_ns()
                    completed = subprocess.run([binary], env=env, capture_output=True, text=True)
                    elapsed = (time.perf_counter_ns() - started) / 1e9
                    log.write(f"trial={trial} position={position} variant={variant} "
                              f"seconds={elapsed:.9f} exit={completed.returncode}\n")
                    log.write(completed.stdout + completed.stderr)
                    completed.check_returncode()
                    if trial:
                        rows.append((trial, position, variant, f"{elapsed:.9f}"))
        write_timing_summary(output, rows)
        measure_resources(output, binaries, environment, settings)


if __name__ == "__main__":
    run()
