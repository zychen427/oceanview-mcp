import unittest

from optics import correct, band, interpolate


class TestOptics(unittest.TestCase):
    def assertListAlmostEqual(self, actual, expected, places=7):
        self.assertIsInstance(actual, list)
        self.assertEqual(len(actual), len(expected))
        for index, (got, want) in enumerate(zip(actual, expected)):
            self.assertAlmostEqual(got, want, places=places, msg=f"index {index}")

    def test_correct_computes_net_percent_and_absorbance(self):
        result = correct(
            [12.0, 8.0, 5.0],
            [2.0, 2.0, 1.0],
            [22.0, 12.0, 11.0],
        )

        self.assertIsInstance(result, dict)
        self.assertEqual(set(result.keys()), {"net", "percent", "absorbance"})
        for key in ("net", "percent", "absorbance"):
            self.assertIsInstance(result[key], list)

        self.assertListAlmostEqual(result["net"], [10.0, 6.0, 4.0])
        self.assertListAlmostEqual(result["percent"], [50.0, 60.0, 40.0])
        self.assertListAlmostEqual(
            result["absorbance"],
            [
                0.3010299956639812,
                0.22184874961635637,
                0.3979400086720376,
            ],
        )

    def test_correct_nonpositive_denominator_sets_optics_to_none(self):
        result = correct(
            [5.0, 4.0, 3.0],
            [2.0, 2.0, 2.0],
            [2.0, 1.0, 0.0],
        )

        self.assertListAlmostEqual(result["net"], [3.0, 2.0, 1.0])
        for key in ("percent", "absorbance"):
            self.assertIsInstance(result[key], list)
            self.assertEqual(result[key], [None, None, None])

    def test_correct_nonpositive_net_keeps_percent_but_not_absorbance(self):
        result = correct(
            [2.0, 1.0, 0.0],
            [2.0, 2.0, 2.0],
            [12.0, 12.0, 12.0],
        )

        self.assertListAlmostEqual(result["net"], [0.0, -1.0, -2.0])
        self.assertListAlmostEqual(result["percent"], [0.0, -10.0, -20.0])
        self.assertIsInstance(result["absorbance"], list)
        self.assertEqual(result["absorbance"], [None, None, None])

    def test_correct_preserves_over_100_percent_and_negative_absorbance(self):
        result = correct(
            [12.0, 17.0],
            [2.0, 2.0],
            [12.0, 12.0],
        )

        self.assertListAlmostEqual(result["net"], [10.0, 15.0])
        self.assertListAlmostEqual(result["percent"], [100.0, 150.0])
        self.assertListAlmostEqual(
            result["absorbance"],
            [0.0, -0.17609125905568124],
        )
        self.assertLess(result["absorbance"][1], 0.0)

    def test_correct_rejects_empty_and_mismatched_lists(self):
        cases = [
            ("all empty", [], [], []),
            ("dark empty", [1.0], [], [1.0]),
            ("reference empty", [1.0], [1.0], []),
            ("sample longer", [1.0, 2.0], [1.0], [1.0]),
            ("reference longer", [1.0, 2.0], [1.0, 2.0], [1.0, 2.0, 3.0]),
        ]

        for name, sample, dark, reference in cases:
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    correct(sample, dark, reference)

    def test_correct_rejects_non_finite_and_boolean_values(self):
        cases = [
            ("sample nan", [float("nan")], [1.0], [2.0]),
            ("sample inf", [float("inf")], [1.0], [2.0]),
            ("dark negative inf", [1.0], [float("-inf")], [2.0]),
            ("reference inf", [1.0], [1.0], [float("inf")]),
            ("sample bool", [True], [1.0], [2.0]),
            ("dark bool", [1.0], [False], [2.0]),
            ("reference bool", [1.0], [1.0], [True]),
        ]

        for name, sample, dark, reference in cases:
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    correct(sample, dark, reference)

    def test_band_interpolates_both_ends_and_integrates(self):
        result = band(
            [0.0, 1.0, 2.0, 3.0],
            [1.0, 2.0, 3.0, 4.0],
            0.5,
            2.5,
        )

        self.assertIsInstance(result, dict)
        self.assertIn("area", result)
        self.assertIn("mean", result)
        self.assertAlmostEqual(result["area"], 5.0)
        self.assertAlmostEqual(result["mean"], 2.5)

    def test_band_integrates_within_a_single_segment(self):
        result = band(
            [0.0, 10.0],
            [0.0, 100.0],
            2.0,
            8.0,
        )

        self.assertAlmostEqual(result["area"], 300.0)
        self.assertAlmostEqual(result["mean"], 50.0)

    def test_band_covers_full_domain_with_uneven_spacing(self):
        result = band(
            [0.0, 1.0, 3.0],
            [2.0, 4.0, 10.0],
            0.0,
            3.0,
        )

        self.assertAlmostEqual(result["area"], 17.0)
        self.assertAlmostEqual(result["mean"], 17.0 / 3.0)

    def test_band_rejects_invalid_bounds(self):
        x = [0.0, 1.0, 2.0]
        y = [1.0, 2.0, 3.0]
        cases = [
            ("equal bounds", 1.0, 1.0),
            ("reversed bounds", 1.5, 1.0),
            ("lo below range", -0.1, 1.0),
            ("hi above range", 1.0, 2.1),
            ("lo nan", float("nan"), 1.0),
            ("hi inf", 1.0, float("inf")),
            ("lo negative inf", float("-inf"), 1.0),
            ("lo bool", True, 2.0),
            ("hi bool", 0.0, True),
        ]

        for name, lo, hi in cases:
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    band(x, y, lo, hi)

    def test_band_rejects_invalid_arrays(self):
        cases = [
            ("empty", [], [], 0.0, 1.0),
            ("length mismatch", [0.0, 1.0, 2.0], [1.0, 2.0], 0.0, 2.0),
            ("x not ascending", [0.0, 2.0, 1.0], [1.0, 2.0, 3.0], 0.0, 1.0),
            ("x duplicate", [0.0, 1.0, 1.0], [1.0, 2.0, 3.0], 0.0, 1.0),
            ("x nan", [0.0, float("nan"), 2.0], [1.0, 2.0, 3.0], 0.0, 2.0),
            ("y inf", [0.0, 1.0, 2.0], [1.0, float("inf"), 3.0], 0.0, 2.0),
            ("x bool", [False, 1.0, 2.0], [1.0, 2.0, 3.0], 0.0, 2.0),
            ("y bool", [0.0, 1.0, 2.0], [0.0, True, 2.0], 0.0, 2.0),
        ]

        for name, x, y, lo, hi in cases:
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    band(x, y, lo, hi)

    def test_band_accepts_dips_and_plateaus(self):
        self.assertEqual(band([0,1,2,3],[3,1,1,3],0,3)["area"], 5)

    def test_interpolate_returns_values_inside_and_at_endpoints(self):
        x = [0.0, 2.0, 4.0, 10.0]
        y = [10.0, 20.0, 40.0, 100.0]
        cases = [
            (0.0, 10.0),
            (1.0, 15.0),
            (2.0, 20.0),
            (3.0, 30.0),
            (7.0, 70.0),
            (10.0, 100.0),
        ]

        for at, expected in cases:
            with self.subTest(at=at):
                value = interpolate(x, y, at)
                self.assertIsInstance(value, (int, float))
                self.assertNotIsInstance(value, bool)
                self.assertAlmostEqual(value, expected)

    def test_interpolate_rejects_extrapolation(self):
        x = [0.0, 1.0, 2.0]
        y = [5.0, 7.0, 9.0]

        for at in (-0.001, 2.001, -1.0, 3.0):
            with self.subTest(at=at):
                with self.assertRaises(ValueError):
                    interpolate(x, y, at)

    def test_interpolate_rejects_invalid_arrays(self):
        cases = [
            ("empty", [], [], 0.0),
            ("empty y", [0.0, 1.0], [], 0.5),
            ("length mismatch", [0.0, 1.0, 2.0], [1.0, 2.0], 0.5),
            ("x descending", [0.0, 2.0, 1.0], [1.0, 2.0, 3.0], 0.5),
            ("x duplicate", [0.0, 1.0, 1.0], [1.0, 2.0, 3.0], 0.5),
            ("x nan", [0.0, float("nan"), 2.0], [1.0, 2.0, 3.0], 0.5),
            ("y negative inf", [0.0, 1.0, 2.0], [1.0, float("-inf"), 3.0], 1.0),
            ("x bool", [False, 1.0, 2.0], [1.0, 2.0, 3.0], 0.5),
            ("y bool", [0.0, 1.0, 2.0], [0.0, True, 2.0], 1.0),
        ]

        for name, x, y, at in cases:
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    interpolate(x, y, at)

    def test_interpolate_rejects_invalid_targets(self):
        x = [0.0, 1.0, 2.0]
        y = [5.0, 7.0, 9.0]
        targets = [
            ("nan", float("nan")),
            ("positive inf", float("inf")),
            ("negative inf", float("-inf")),
            ("true bool", True),
            ("false bool", False),
        ]

        for name, at in targets:
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    interpolate(x, y, at)


if __name__ == "__main__":
    unittest.main()
