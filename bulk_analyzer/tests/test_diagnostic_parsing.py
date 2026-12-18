"""
Regression tests for bulk_analyzer.diagnostic_parsing (standard-library unittest).

Expected values are derived from the *message formats declared in
CodeMetricsAnalyzer.Analyzers/Diagnostics/DiagnosticDescriptors.cs* and from the
C# comparison semantics (diagnostic emitted iff value > threshold, MI iff value < threshold),
NOT from the Python implementation under test.

Run from the repository root:
    python -m unittest discover -s bulk_analyzer/tests -t . -v
"""

import logging
import os
import tempfile
import unittest

from bulk_analyzer import diagnostic_parsing as dp

# (diagnostic id, message exactly as formatted by DiagnosticDescriptors.cs, symbol, metric name, value)
MESSAGES = [
    ("CMA0001", "Method 'Foo' has a high bumpy road score (1.23)", "Foo", "bumpy_road_score", 1.23),
    ("CMA0002", "Method 'Foo' has 7 parameters, which exceeds the defined threshold of 2", "Foo", "parameter_count", 7.0),
    ("CMA0003", "Class 'Foo' has a high LCOM4 score (6 components)", "Foo", "lcom4_score", 6.0),
    ("CMA0004", "Class 'Foo' has a high LCOM5 score (0.75)", "Foo", "lcom5_score", 0.75),
    ("CMA0005", "Method 'Foo' has a low maintainability index (45.67)", "Foo", "maintainability_index", 45.67),
    ("CMA0006", "Method 'Foo' has a high cyclomatic complexity (8)", "Foo", "cyclomatic_complexity", 8.0),
    ("CMA0007", "'Foo' has a high class coupling value (12)", "Foo", "class_coupling", 12.0),
]


def _xml(diagnostics, configuration_xml=""):
    """Build an analyzer XML document with the same structure as XmlResultExporter."""
    items = "".join(
        f'<Diagnostic Id="{i}"><Severity>Warning</Severity><Message>{m}</Message>'
        f'<FilePath>src/F{n}.cs</FilePath><Location Line="{n + 1}" Character="1"/></Diagnostic>'
        for n, (i, m) in enumerate(diagnostics)
    )
    return (
        "<CodeMetricsAnalyzer>" + configuration_xml +
        "<CodeAnalysis><Summary/><Projects>"
        '<Project Name="P" FilePath="P.csproj"><Diagnostics>' + items + "</Diagnostics></Project>"
        "</Projects></CodeAnalysis></CodeMetricsAnalyzer>"
    )


def _write(text):
    fd, path = tempfile.mkstemp(suffix=".xml")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    return path


class MessageParsingTests(unittest.TestCase):
    def test_every_message_format_yields_metric_value_and_symbol(self):
        for diag_id, message, symbol, metric, value in MESSAGES:
            with self.subTest(diag_id=diag_id):
                self.assertEqual(dp._parse_metric_from_message(message), (metric, value))
                self.assertEqual(dp._parse_symbol_from_message(message), symbol)

    def test_lcom5_negative_zero_is_parsed(self):
        # LCOM5 = (a - k*l)/(l - k*l) is -0.0 when a == k*l; .NET prints F2 of -0.0 as "-0.00".
        metric, value = dp._parse_metric_from_message("Class 'Foo' has a high LCOM5 score (-0.00)")
        self.assertEqual(metric, "lcom5_score")
        self.assertEqual(value, 0.0)


class XmlParsingTests(unittest.TestCase):
    def test_all_seven_diagnostics_are_fully_parsed_from_xml(self):
        path = _write(_xml([(i, m) for i, m, *_ in MESSAGES]))
        self.addCleanup(os.remove, path)
        records = {r["diagnostic_id"]: r for r in dp.parse_xml_output(path)}
        self.assertEqual(set(records), {i for i, *_ in MESSAGES})
        for diag_id, _message, symbol, metric, value in MESSAGES:
            with self.subTest(diag_id=diag_id):
                self.assertEqual(records[diag_id]["symbol"], symbol)
                self.assertEqual(records[diag_id]["metric_name"], metric)
                self.assertEqual(records[diag_id]["metric_value"], value)

    def test_unparsable_message_of_known_diagnostic_is_reported_not_silent(self):
        path = _write(_xml([("CMA0003", "Class 'Foo' has a surprising new message")]))
        self.addCleanup(os.remove, path)
        with self.assertLogs(dp.logger, level=logging.WARNING):
            records = dp.parse_xml_output(path)
        self.assertIsNone(records[0]["metric_value"])


class ThresholdSemanticsTests(unittest.TestCase):
    """C# emits a diagnostic iff value > threshold (MI: value < threshold). Python must not disagree at the boundary."""

    CASES = [
        # diag id, metric, section, key, comparison
        ("CMA0001", "bumpy_road_score", "BumpyRoadAnalysis", "BumpynessThreshold", "gt"),
        ("CMA0002", "parameter_count", "FunctionParameterCountAnalysis", "ParameterCountThreshold", "gt"),
        ("CMA0003", "lcom4_score", "LCOM4Analysis", "CohesionThreshold", "gt"),
        ("CMA0004", "lcom5_score", "LCOM5Analysis", "CohesionThreshold", "gt"),
        ("CMA0005", "maintainability_index", "MaintainabilityIndexAnalysis", "MinimumMaintainabilityIndex", "lt"),
        ("CMA0006", "cyclomatic_complexity", "CyclomaticComplexityAnalysis", "MaximumComplexity", "gt"),
        ("CMA0007", "class_coupling", "ClassCouplingAnalysis", "MaximumClassCoupling", "gt"),
    ]

    def test_value_equal_to_threshold_is_never_a_violation(self):
        for diag_id, metric, section, key, _cmp in self.CASES:
            with self.subTest(metric=metric):
                t = dp.THRESHOLDS[section][key]
                self.assertFalse(dp._passes_threshold(
                    {"diagnostic_id": diag_id, "metric_name": metric, "metric_value": float(t)}))

    def test_value_beyond_threshold_is_a_violation(self):
        for diag_id, metric, section, key, cmp in self.CASES:
            with self.subTest(metric=metric):
                t = dp.THRESHOLDS[section][key]
                value = float(t) + (0.5 if cmp == "gt" else -0.5)
                self.assertTrue(dp._passes_threshold(
                    {"diagnostic_id": diag_id, "metric_name": metric, "metric_value": value}))

    def test_thresholds_embedded_in_xml_override_python_defaults(self):
        config = (
            "<Configuration>"
            '<BumpyRoadAnalysis BumpynessThreshold="2"/>'
            '<FunctionParameterCountAnalysis ParameterCountThreshold="4"/>'
            '<LCOM4Analysis CohesionThreshold="4" MinimumMethodCount="2" MinimumMemberCount="1"/>'
            '<LCOM5Analysis CohesionThreshold="0.5" MinimumMethodCount="2" MinimumMemberCount="1"/>'
            '<MaintainabilityIndexAnalysis MinimumMaintainabilityIndex="65"/>'
            '<CyclomaticComplexityAnalysis MaximumComplexity="6"/>'
            '<ClassCouplingAnalysis MaximumClassCoupling="15"/>'
            "</Configuration>"
        )
        path = _write(_xml([("CMA0003", "Class 'Foo' has a high LCOM4 score (5 components)")], config))
        self.addCleanup(os.remove, path)
        thresholds = dp.read_xml_thresholds(path)
        self.assertEqual(thresholds["LCOM4Analysis"]["CohesionThreshold"], 4)
        self.assertEqual(thresholds["LCOM5Analysis"]["CohesionThreshold"], 0.5)
        diag = {"diagnostic_id": "CMA0003", "metric_name": "lcom4_score", "metric_value": 5.0}
        # 5 components > 4 (the threshold the analyzer actually used) -> violation,
        # although the hard-coded Python default (7) would have discarded it.
        self.assertTrue(dp._passes_threshold(diag, thresholds))

    def test_xml_without_configuration_yields_no_thresholds(self):
        path = _write(_xml([("CMA0006", "Method 'Foo' has a high cyclomatic complexity (8)")]))
        self.addCleanup(os.remove, path)
        self.assertIsNone(dp.read_xml_thresholds(path))


class EntityCountingTests(unittest.TestCase):
    def test_class_coupling_is_counted_as_a_class_not_a_method(self):
        records = [
            {"diagnostic_id": "CMA0007", "symbol": "Foo"},   # class-level
            {"diagnostic_id": "CMA0006", "symbol": "Bar"},   # method-level
        ]
        self.assertEqual(dp._count_methods_and_classes(records), (1, 1))


class AuthoritativeThresholds(unittest.TestCase):
    def test_python_default_thresholds_are_exactly_the_analyzer_appsettings(self):
        import json
        with open(dp.AUTHORITATIVE_APPSETTINGS, encoding="utf-8") as fh:
            self.assertEqual(dp.THRESHOLDS, json.load(fh))

    def test_missing_configuration_is_an_error_not_a_silent_default(self):
        with self.assertRaises(dp.ThresholdConfigError):
            dp.load_authoritative_thresholds("/nonexistent/appsettings.json")


if __name__ == "__main__":
    unittest.main()
