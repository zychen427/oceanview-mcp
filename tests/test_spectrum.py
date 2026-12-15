import csv
import pathlib
import tempfile
import unittest

from spectrum import save_csv, summarize


def _read_csv_rows(path):
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.reader(handle))


class SpectrumTests(unittest.TestCase):
    def _assert_summarize_invalid(self, cases):
        for x, y in cases:
            with self.subTest(x=x, y=y):
                with self.assertRaises(ValueError):
                    summarize(x, y)

    def _assert_csv_roundtrip(self, path, x, y):
        self.assertIsInstance(path, pathlib.Path)
        self.assertTrue(path.is_file())
        self.assertEqual(path.suffix.lower(), ".csv")
        path.read_bytes().decode("utf-8")
        rows = _read_csv_rows(path)
        self.assertEqual(rows[0], ["x", "y"])
        self.assertEqual(len(rows), len(x) + 1)
        for row, expected_x, expected_y in zip(rows[1:], x, y):
            self.assertEqual(len(row), 2)
            self.assertEqual(float(row[0]), expected_x)
            self.assertEqual(float(row[1]), expected_y)

    def test_summarize_returns_exact_statistics(self):
        x = [0.1234567890123456, -3.75, 123456789.12345679, 2]
        y = [1.0000000000000002, 0.30000000000000004, -2, 0.1234567890123456]

        result = summarize(x, y)

        self.assertIsInstance(result, dict)
        expected = {
            "count": 4,
            "x_min": -3.75,
            "x_max": 123456789.12345679,
            "y_min": -2,
            "y_max": 1.0000000000000002,
            "peak_x": 0.1234567890123456,
        }
        for key, value in expected.items():
            with self.subTest(key=key):
                self.assertIn(key, result)
                self.assertEqual(result[key], value)

    def test_summarize_peak_x_uses_first_max_in_original_order(self):
        x = [5.5, 2.25, 9.25, 0.75]
        y = [3.0, 8.5, 8.5, 1.0]

        result = summarize(x, y)

        self.assertEqual(result["count"], 4)
        self.assertEqual(result["peak_x"], 2.25)
        self.assertEqual(result["y_max"], 8.5)
        self.assertEqual(result["x_min"], 0.75)
        self.assertEqual(result["x_max"], 9.25)

    def test_summarize_handles_single_point(self):
        result = summarize([-4.5], [7.25])

        self.assertEqual(result["count"], 1)
        self.assertEqual(result["x_min"], -4.5)
        self.assertEqual(result["x_max"], -4.5)
        self.assertEqual(result["y_min"], 7.25)
        self.assertEqual(result["y_max"], 7.25)
        self.assertEqual(result["peak_x"], -4.5)

    def test_summarize_rejects_empty_inputs(self):
        self._assert_summarize_invalid([
            ([], []),
            ([], [1.0]),
            ([1.0], []),
        ])

    def test_summarize_rejects_mismatched_lengths(self):
        self._assert_summarize_invalid([
            ([1.0, 2.0], [1.0]),
            ([1.0], [1.0, 2.0, 3.0]),
        ])

    def test_summarize_rejects_nan_and_infinity(self):
        self._assert_summarize_invalid([
            ([float("nan")], [1.0]),
            ([1.0], [float("nan")]),
            ([float("inf")], [1.0]),
            ([float("-inf")], [1.0]),
            ([1.0], [float("inf")]),
            ([1.0], [float("-inf")]),
        ])

    def test_summarize_rejects_bool_and_non_numbers(self):
        self._assert_summarize_invalid([
            ([True], [1.0]),
            ([1.0], [False]),
            (["1.0"], [2.0]),
            ([2.0], ["3.0"]),
            ([None], [1.0]),
            ([1.0], [None]),
            ([1 + 2j], [1.0]),
            ([[1.0]], [1.0]),
        ])

    def test_save_csv_writes_utf8_csv_with_header_and_roundtrips(self):
        x = [0.1234567890123456, -3.75, 123456789.12345679, 2]
        y = [1.0000000000000002, 0.30000000000000004, -2, 0.1234567890123456]

        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            saved = save_csv(folder, x, y)

            self.assertEqual(saved.resolve().parent, folder.resolve())
            self._assert_csv_roundtrip(saved, x, y)

    def test_save_csv_preserves_row_order_with_duplicates(self):
        x = [5.5, -1.25, 5.5, 0.0, -99.75]
        y = [2.0, 2.0, -7.125, 2.0, 2.0]

        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            saved = save_csv(folder, x, y)

            self.assertEqual(saved.resolve().parent, folder.resolve())
            self._assert_csv_roundtrip(saved, x, y)

    def test_save_csv_consecutive_calls_are_unique_and_do_not_overwrite(self):
        x_a = [1.5, -2.0, 3.25]
        y_a = [0.5, 4.0, -1.0]
        x_b = [10.0, 20.0]
        y_b = [-3.5, 6.25]

        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)

            first = save_csv(folder, x_a, y_a)
            second = save_csv(folder, x_a, y_a)
            third = save_csv(folder, x_b, y_b)

            paths = [first, second, third]
            for path in paths:
                self.assertIsInstance(path, pathlib.Path)
            self.assertEqual(len({path.resolve() for path in paths}), 3)
            entries = {entry.resolve() for entry in folder.iterdir()}
            self.assertEqual(entries, {path.resolve() for path in paths})

            self._assert_csv_roundtrip(first, x_a, y_a)
            self._assert_csv_roundtrip(second, x_a, y_a)
            self._assert_csv_roundtrip(third, x_b, y_b)

    def test_save_csv_rejects_bad_shape_and_nonfinite_without_files(self):
        cases = [
            ([], []),
            ([], [1.0]),
            ([1.0], []),
            ([1.0, 2.0], [1.0]),
            ([1.0], [1.0, 2.0]),
            ([float("nan")], [1.0]),
            ([1.0], [float("nan")]),
            ([float("inf")], [1.0]),
            ([1.0], [float("-inf")]),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            for x, y in cases:
                with self.subTest(x=x, y=y):
                    with self.assertRaises(ValueError):
                        save_csv(folder, x, y)
                    self.assertEqual(list(folder.iterdir()), [])

    def test_save_csv_rejects_bool_and_non_numeric_without_files(self):
        cases = [
            ([True], [1.0]),
            ([1.0], [False]),
            ([False], [True]),
            (["1.0"], [2.0]),
            ([2.0], ["3.0"]),
            ([None], [1.0]),
            ([1.0], [None]),
            ([1 + 2j], [1.0]),
            ([[1.0]], [1.0]),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            for x, y in cases:
                with self.subTest(x=x, y=y):
                    with self.assertRaises(ValueError):
                        save_csv(folder, x, y)
                    self.assertEqual(list(folder.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
