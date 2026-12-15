"""Timing-plan checks, not physical speed or waveform measurements."""
import importlib.util
from pathlib import Path
import unittest


class RPMProfileTests(unittest.TestCase):
    def test_count_ramp_and_no_commanded_overspeed(self):
        path = Path(__file__).resolve().parents[1] / 'firmware/linear_stage/rpm_300_test.py'
        spec = importlib.util.spec_from_file_location('rpm_profile', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        waveform = module.make_profile()
        self.assertEqual(len(waveform), 6400)
        self.assertTrue(all(waveform[i] == 10 for i in range(0, 6400, 2)))
        periods = tuple(waveform[i] + waveform[i+1] for i in range(0, 6400, 2))
        self.assertEqual(min(periods), 63)
        self.assertEqual(max(periods), 625)
        self.assertEqual(periods[:400], periods[-400:][::-1])
        self.assertTrue(all(a >= b for a, b in zip(periods[:399], periods[1:400])))
        self.assertLessEqual(1000000 / min(periods) * 60 / 3200, 300)
        self.assertEqual(sum(waveform), 426798)

    def test_extended_count_and_invalid_bounds(self):
        path = Path(__file__).resolve().parents[1] / 'firmware/linear_stage/rpm_300_test.py'
        spec = importlib.util.spec_from_file_location('rpm_profile_bounds', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        waveform = module.make_profile(32000)
        self.assertEqual(len(waveform), 64000)
        self.assertEqual(sum(waveform), 2241198)
        self.assertEqual(len(waveform) // 64, 1000)
        for pulses in (True, 799, 300001, 300000.0):
            with self.subTest(pulses=pulses), self.assertRaises(ValueError):
                module.make_profile(pulses)

    def test_60000_pulse_profile_count_and_duration(self):
        path = Path(__file__).resolve().parents[1] / 'firmware/linear_stage/rpm_300_test.py'
        spec = importlib.util.spec_from_file_location('rpm_60000', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        waveform = module.make_profile(60000)
        self.assertEqual(len(waveform), 120000)
        self.assertEqual(sum(waveform), 4005198)
        self.assertEqual(len(waveform) // 64, 1875)
        self.assertTrue(all(value >= 53 for value in waveform[1::2]))

    def test_120000_pulse_profile_count_and_duration(self):
        path = Path(__file__).resolve().parents[1] / 'firmware/linear_stage/rpm_300_test.py'
        spec = importlib.util.spec_from_file_location('rpm_120000', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        waveform = module.make_profile(120000)
        self.assertEqual(len(waveform), 240000)
        self.assertEqual(sum(waveform), 7785198)
        self.assertEqual(len(waveform) // 64, 3750)
        self.assertTrue(all(value >= 53 for value in waveform[1::2]))

    def test_shared_batches_exactly_match_profiles_and_large_count(self):
        path = Path(__file__).resolve().parents[1] / 'firmware/linear_stage/rpm_300_test.py'
        spec = importlib.util.spec_from_file_location('rpm_batches', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for pulses in (800, 801, 3200, 32001):
            batches = module.make_batches(pulses)
            self.assertEqual(tuple(v for batch in batches for v in batch), module.make_profile(pulses))
            self.assertTrue(all(len(batch) <= 64 and len(batch) % 2 == 0 for batch in batches))
        batches = module.make_batches(300000)
        self.assertEqual(sum(len(batch) // 2 for batch in batches), 300000)
        self.assertEqual(sum(sum(batch) for batch in batches), 19125198)
        self.assertLessEqual(len(set(id(batch) for batch in batches)), 28)
        for bad in (True, 799, 300001):
            with self.assertRaises(ValueError):
                module.make_batches(bad)
