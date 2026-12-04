"""QC evidence keeps the units and values that determine each membership change."""
import tempfile
import unittest
from pathlib import Path

from core.qc_preview import compute_qc_preview


HEADER = "dataset_id,sample_id,cell_id,n_features,mito_pct"
CONFIG = {
    "schema_version": 1, "dataset_id": "study", "min_features": 200, "max_mito_pct": 5,
    "mito_unit": "percent", "missing_policy": "error",
}


class QcMembershipTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def table(self, content, name="metrics.csv"):
        path = self.root / name
        path.write_text(content, encoding="utf-8")
        return path

    def preview(self, path, **kwargs):
        return compute_qc_preview(csv_path=path, baseline_config=CONFIG, candidate_config=CONFIG, **kwargs)

    def test_percent_and_fraction_are_distinguished_by_declaration(self):
        header = HEADER + ",mito_unit\n"
        for value, retained in [("6", 0), ("0.06", 1)]:
            with self.subTest(percent=value):
                result = self.preview(self.table(header + f"study,s,001,200,{value},percent\n"))
                self.assertEqual(result["totals"]["candidate_retained_count"], retained)
                self.assertEqual(result["import_summary"]["mito_unit_source"], "declared_column")

        for other_unit in ("fraction", "", "unknown"):
            with self.subTest(unit=other_unit):
                path = self.table(header + "study,s,001,200,0.06,percent\n"
                                  + f"study,s,002,200,0.06,{other_unit}\n")
                result = self.preview(path)
                self.assertFalse(result["approvable"])
                self.assertEqual(result["error_code"], "input_unit_mismatch")
                invalid = result["import_summary"]["invalid_rows"]
                self.assertEqual([(e["identity"]["cell_id"], e["field"]) for e in invalid], [("002", "mito_unit")])
                self.assertNotIn("sets", result)

    def test_legacy_csv_preserves_percent_assumption_and_reports_it(self):
        path = self.table(HEADER + "\nstudy,s,001,200,0.06\n")
        result = self.preview(path)
        self.assertEqual(result["import_summary"]["mito_unit_source"], "schema_default")
        self.assertEqual(result["records"][0]["mito_pct"], 0.06)
        self.assertTrue(result["records"][0]["candidate_passed"])

    def test_duplicate_metric_header_cannot_hide_excluded_cells(self):
        path = self.table(HEADER + ", mito_pct \nstudy,s,001,200,6,0.06\n")
        result = self.preview(path)
        self.assertFalse(result["approvable"])
        self.assertEqual(result["error_code"], "duplicate_columns")
        self.assertEqual(result["import_summary"]["duplicate_columns"], ["mito_pct"])
        good = self.table(HEADER.replace("mito_pct", " mito_pct ") + "\nstudy,s,001,200,4\n")
        self.assertTrue(self.preview(good)["records"][0]["candidate_passed"])

    def test_baseline_unit_mismatch_identifies_the_baseline_table(self):
        header = HEADER + ",mito_unit\n"
        base = self.table(header + "study,s,001,200,0.06,fraction\n", "baseline.csv")
        current = self.table(header + "study,s,001,200,6,percent\n")
        result = self.preview(current, baseline_csv_path=base)
        self.assertEqual(result["error_code"], "input_unit_mismatch")
        self.assertNotEqual(result["baseline_input_digest"], result["input_digest"])
        self.assertEqual(result["baseline_import_summary"]["invalid_rows"][0]["field"], "mito_unit")
        self.assertEqual(result["import_summary"]["invalid_rows"], [])

    def test_changed_cell_exposes_both_values_and_exact_boundary_reason(self):
        above = "5.0000000000000000001"
        base = self.table(HEADER + f"\nstudy,s,001,200,{above}\n", "baseline.csv")
        current = self.table(HEADER + "\nstudy,s,001,200,5\n")
        result = self.preview(current, baseline_csv_path=base)
        record, = result["records"]
        self.assertEqual(record["transition"], "newly_retained")
        self.assertEqual(record["mito_pct"], 5)
        self.assertEqual(record["baseline_metrics"]["mito_pct"], above)
        self.assertEqual(record["baseline_reasons"], ["mito_pct_above_max"])
        self.assertEqual(record["candidate_reasons"], [])
        self.assertEqual(result["sets"]["newly_retained"], [record["identity"]])
        self.assertEqual(result["per_sample"][0]["newly_retained_count"], 1)
