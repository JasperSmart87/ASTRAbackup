"""Actual reused ADAS core: numeric, deterministic, paired-subject uncertainty."""
import unittest
from unittest.mock import patch

from tools import adas_statistics


class AdasBootstrapTest(unittest.TestCase):
    def test_correct_percentile_units_numeric_bounds_and_deterministic_seed(self):
        import numpy as np
        percentile = np.percentile
        with patch.object(np, "percentile", wraps=percentile) as spy:
            first = adas_statistics.bootstrap_confidence_interval([0.0, 1.0], seed=19)
        second = adas_statistics.bootstrap_confidence_interval([0.0, 1.0], seed=19)
        self.assertEqual(first, second)
        self.assertAlmostEqual(spy.call_args_list[0].args[1], 2.5)
        self.assertAlmostEqual(spy.call_args_list[1].args[1], 97.5)
        self.assertEqual((first["lower"], first["upper"], first["mean"]), (0.0, 1.0, .5))

    def test_uniform_positive_and_negative_gains_keep_their_units(self):
        positive = adas_statistics.bootstrap_confidence_interval([.25, .25, .25])
        negative = adas_statistics.bootstrap_confidence_interval([-.5, -.5])
        self.assertEqual((positive["lower"], positive["upper"]), (.25, .25))
        self.assertEqual((negative["lower"], negative["upper"]), (-.5, -.5))

    def test_bootstrap_never_changes_process_wide_random_state(self):
        import numpy as np
        before = np.random.get_state()
        adas_statistics.bootstrap_confidence_interval([-.1, .5, 1], seed=821)
        after = np.random.get_state()
        self.assertEqual(before[0], after[0])
        self.assertTrue(np.array_equal(before[1], after[1]))
        self.assertEqual(before[2:], after[2:])

    def test_insufficient_coverage_nonfinite_and_invalid_config_refused(self):
        for values in ([], [1], [1, float("nan")], [1, float("inf")], [True, 1]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                adas_statistics.bootstrap_confidence_interval(values)
        for options in ({"confidence_level": 0}, {"confidence_level": 1},
                        {"num_bootstrap_samples": 20}, {"seed": -1}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                adas_statistics.bootstrap_confidence_interval([0, 1], **options)


if __name__ == "__main__":
    unittest.main()
