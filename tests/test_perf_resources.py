"""Check resource accounting with synthetic fixtures, never benchmark evidence."""
import csv
import importlib.util
import math
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "perf", Path(__file__).resolve().parents[1] / "scripts/run_week3_perf.py")
perf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(perf)


class ResourceAccountingTests(unittest.TestCase):
    def test_rejects_missing_duplicate_or_wrong_unit(self):
        for text in (
            "VmPeak: 100 kB\nVmStk: 10 kB\n",
            "VmPeak: 100 MB\nVmHWM: 90 kB\nVmStk: 10 kB\n",
            "VmPeak: 100 kB\nVmPeak: 101 kB\nVmHWM: 90 kB\nVmStk: 10 kB\n",
            "VmPeak: 100 kB\nVmHWM: 0 kB\nVmStk: 10 kB\n",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                perf.parse_memory(text)

    def test_warmup_exclusion_units_and_native_deltas(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binaries = {name: root / name for name in ("native", "asan")}
            binaries["native"].write_bytes(b"n" * 100)
            binaries["asan"].write_bytes(b"a" * 250)
            counts = dict.fromkeys(perf.VARIANTS, 0)

            def fake_run(command, **kwargs):
                if command[0] == "strip":
                    source = Path(command[4])
                    size = 50 if source.name == "native" else 150
                    Path(command[3]).write_bytes(b"s" * size)
                    return subprocess.CompletedProcess(command, 0)
                self.assertEqual(command[1:], ["--resource-metrics"])
                options = kwargs["env"].get("ASAN_OPTIONS", "")
                variant = ("native" if command[0].name == "native" else
                           "asan_q64" if options.endswith("=64") else "asan_q0")
                counts[variant] += 1
                # A huge warmup ensures it cannot silently contaminate means.
                base = 999999 if counts[variant] == 1 else {
                    "native": 100, "asan_q0": 200, "asan_q64": 300}[variant]
                if counts[variant] > 1:
                    base += counts[variant] - 6
                return subprocess.CompletedProcess(
                    command, 0, f"VmPeak: {base*10} kB\nVmHWM: {base} kB\nVmStk: 10 kB\n", "")

            with patch.object(perf.subprocess, "run", side_effect=fake_run):
                perf.measure_resources(root, binaries, {}, "detect_leaks=0")
            self.assertEqual(set(counts.values()), {10})
            with (root / "memory_raw.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 27)
            for variant in perf.VARIANTS:
                samples = [row for row in rows if row["variant"] == variant]
                self.assertEqual({int(row["trial"]) for row in samples}, set(range(1, 10)))
                for position in ("1", "2", "3"):
                    self.assertEqual(sum(row["position"] == position for row in samples), 3)
            with (root / "memory_summary.csv").open() as stream:
                summaries = list(csv.DictReader(stream))
            q64 = next(row for row in summaries if row["metric"] == "peak_rss"
                       and row["variant"] == "asan_q64")
            self.assertEqual(float(q64["mean_kib"]), 300)
            self.assertEqual(float(q64["delta_to_native_kib"]), 200)
            self.assertEqual(float(q64["ratio_to_native"]), 3)
            self.assertEqual(float(q64["increase_pct"]), 200)
            self.assertAlmostEqual(float(q64["sample_sd_kib"]), math.sqrt(7.5), places=6)
            with (root / "binary_size.csv").open() as stream:
                sizes = list(csv.DictReader(stream))
            asan = next(row for row in sizes if row["build"] == "asan"
                        and row["file_kind"] == "stripped")
            self.assertEqual(int(asan["delta_to_native_bytes"]), 100)
            self.assertEqual(float(asan["ratio_to_native"]), 3)
            self.assertEqual(binaries["native"].stat().st_size, 100)

    def test_failed_process_is_not_a_successful_memory_sample(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = subprocess.CompletedProcess([], 1, "", "allocation failed\n")
            with patch.object(perf.subprocess, "run", return_value=result):
                with self.assertRaises(subprocess.CalledProcessError):
                    perf.measure_resources(root, {"native": root / "native"}, {}, "")
            with (root / "memory_raw.csv").open() as stream:
                self.assertEqual(list(csv.DictReader(stream)), [])
            self.assertFalse((root / "memory_summary.csv").exists())
            self.assertIn("allocation failed", (root / "memory_execution.log").read_text())


if __name__ == "__main__":
    unittest.main()
