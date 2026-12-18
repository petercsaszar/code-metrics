"""
diagnostic_parsing.py

Import-safe (standard-library only) helpers that turn CodeMetricsAnalyzer XML
output into per-diagnostic records: message parsing, XML parsing, threshold
filtering and entity counting.

These functions were extracted *verbatim* from ``method_analyzer.py`` so that
they can be unit-tested without a GitLab ``config.yml`` or GitPython.
``method_analyzer`` re-exports every name below, so existing imports keep working.
"""

import logging
import os
import re
import xml.etree.ElementTree as ET

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Regex patterns for extracting the symbol name and numeric value from each
# diagnostic message format (see DiagnosticDescriptors.cs).
# ---------------------------------------------------------------------------
_METHOD_PATTERNS: list[tuple[str, re.Pattern]] = [
    # CMA0001 – Bumpy Road:        "Method 'X' has a high bumpy road score (1.23)"
    ("bumpy_road_score",       re.compile(r"Method '([^']+)' has a high bumpy road score \(([\d.]+)\)")),
    # CMA0002 – FPC:               "Method 'X' has N parameters, which exceeds the defined threshold of M"
    ("parameter_count",        re.compile(r"Method '([^']+)' has (\d+) parameters")),
    # CMA0005 – Maintainability:   "Method 'X' has a low maintainability index (45.67)"
    ("maintainability_index",  re.compile(r"Method '([^']+)' has a low maintainability index \(([\d.]+)\)")),
    # CMA0006 – Cyclomatic:        "Method 'X' has a high cyclomatic complexity (8)"
    ("cyclomatic_complexity",  re.compile(r"Method '([^']+)' has a high cyclomatic complexity \(([\d.]+)\)")),
    # CMA0003 – LCOM4 (class):     "Class 'X' has a high LCOM4 score (2.00)"
    ("lcom4_score",            re.compile(r"Class '([^']+)' has a high LCOM4 score \(([\d.]+)\)")),
    # CMA0004 – LCOM5 (class):     "Class 'X' has a high LCOM5 score (0.75)"
    ("lcom5_score",            re.compile(r"Class '([^']+)' has a high LCOM5 score \(([\d.]+)\)")),
    # CMA0007 – ClassCoupling:     "'X' has a high class coupling value (12)"
    ("class_coupling",         re.compile(r"'([^']+)' has a high class coupling value \(([\d.]+)\)")),
]



def _parse_metric_from_message(message: str) -> tuple[str | None, float | None]:
    """Return (metric_name, numeric_value) by matching against known message patterns."""
    for metric_name, pattern in _METHOD_PATTERNS:
        m = pattern.search(message)
        if m:
            return metric_name, float(m.group(2))
    return None, None


def _parse_symbol_from_message(message: str) -> str | None:
    """Return the method / class name embedded in a diagnostic message."""
    for _, pattern in _METHOD_PATTERNS:
        m = pattern.search(message)
        if m:
            return m.group(1)
    return None


# ---------------------------------------------------------------------------
# Parsing a single XML output file
# ---------------------------------------------------------------------------

def parse_xml_output(xml_path: str) -> list[dict]:
    """
    Parse a CodeMetricsAnalyzer XML output file and return a flat list of
    per-diagnostic records enriched with symbol name and metric value.

    Each record::

        {
            "diagnostic_id":    "CMA0006",
            "diagnostic_title": "High Cyclomatic Complexity",
            "severity":         "Warning",
            "message":          "Method 'Foo' has a high cyclomatic complexity (8)",
            "symbol":           "Foo",
            "metric_name":      "cyclomatic_complexity",
            "metric_value":     8.0,
            "file_path":        "relative/path/to/File.cs",
            "line":             42,
            "character":        8,
            "project_name":     "MyProject",
            "project_file":     "path/to/MyProject.csproj",
        }
    """
    if not os.path.exists(xml_path):
        logger.warning("XML file not found: %s", xml_path)
        return []

    try:
        tree = ET.parse(xml_path)
    except ET.ParseError as exc:
        logger.error("Cannot parse XML file %s: %s", xml_path, exc)
        return []

    root = tree.getroot()
    records: list[dict] = []

    for project_el in root.findall(".//Projects/Project"):
        project_name = project_el.get("Name", "")
        project_file = project_el.get("FilePath", "")

        for diag_el in project_el.findall(".//Diagnostics/Diagnostic"):
            diag_id = diag_el.get("Id", "")
            severity = diag_el.findtext("Severity", "")
            message = diag_el.findtext("Message", "")
            file_path = diag_el.findtext("FilePath", "")

            location_el = diag_el.find("Location")
            line = int(location_el.get("Line", 0)) if location_el is not None else 0
            character = int(location_el.get("Character", 0)) if location_el is not None else 0

            # Derive a human-readable title from the Summary section if available
            title_el = root.find(f".//Summary/Diagnostic[@Id='{diag_id}']")
            diagnostic_title = title_el.get("Title", "") if title_el is not None else ""

            symbol = _parse_symbol_from_message(message)
            metric_name, metric_value = _parse_metric_from_message(message)

            records.append(
                {
                    "diagnostic_id": diag_id,
                    "diagnostic_title": diagnostic_title,
                    "severity": severity,
                    "message": message,
                    "symbol": symbol,
                    "metric_name": metric_name,
                    "metric_value": metric_value,
                    "file_path": file_path,
                    "line": line,
                    "character": character,
                    "project_name": project_name,
                    "project_file": project_file,
                }
            )

    return records


# ---------------------------------------------------------------------------
# Thresholds Configuration
# ---------------------------------------------------------------------------
THRESHOLDS = {
    "BumpyRoadAnalysis": {
        "BumpynessThreshold": 5
    },
    "FunctionParameterCountAnalysis": {
        "ParameterCountThreshold": 4
    },
    "LCOM5Analysis": {
        "CohesionThreshold": 0.3,
        "MinimumMethodCount": 2,
        "MinimumFieldCount": 1
    },
    "LCOM4Analysis": {
        "CohesionThreshold": 7,
        "MinimumMethodCount": 2,
        "MinimumFieldCount": 1
    },
    "MaintainabilityIndexAnalysis": {
        "MinimumMaintainabilityIndex": 65
    },
    "CyclomaticComplexityAnalysis": {
        "MaximumComplexity": 5
    },
    "ClassCouplingAnalysis": {
        "MaximumClassCoupling": 21
    }
}

def _passes_threshold(diagnostic: dict) -> bool:
    """
    Check if a diagnostic passes the configured thresholds.
    Returns True if the diagnostic should be included (i.e., it violates the threshold).
    """
    metric_name = diagnostic.get("metric_name")
    metric_value = diagnostic.get("metric_value")
    diagnostic_id = diagnostic.get("diagnostic_id")
    
    if metric_value is None or metric_name is None:
        # If we can't parse the metric, include it by default
        return True
    
    # CMA0001 - Bumpy Road Analysis
    if diagnostic_id == "CMA0001" or metric_name == "bumpy_road_score":
        threshold = THRESHOLDS["BumpyRoadAnalysis"]["BumpynessThreshold"]
        return metric_value >= threshold
    
    # CMA0002 - Function Parameter Count Analysis
    if diagnostic_id == "CMA0002" or metric_name == "parameter_count":
        threshold = THRESHOLDS["FunctionParameterCountAnalysis"]["ParameterCountThreshold"]
        return metric_value > threshold
    
    # CMA0005 - Maintainability Index Analysis
    if diagnostic_id == "CMA0005" or metric_name == "maintainability_index":
        threshold = THRESHOLDS["MaintainabilityIndexAnalysis"]["MinimumMaintainabilityIndex"]
        return metric_value < threshold
    
    # CMA0006 - Cyclomatic Complexity Analysis
    if diagnostic_id == "CMA0006" or metric_name == "cyclomatic_complexity":
        threshold = THRESHOLDS["CyclomaticComplexityAnalysis"]["MaximumComplexity"]
        return metric_value > threshold
    
    # CMA0003 - LCOM4 Analysis
    if diagnostic_id == "CMA0003" or metric_name == "lcom4_score":
        threshold = THRESHOLDS["LCOM4Analysis"]["CohesionThreshold"]
        return metric_value > threshold
    
    # CMA0004 - LCOM5 Analysis
    if diagnostic_id == "CMA0004" or metric_name == "lcom5_score":
        threshold = THRESHOLDS["LCOM5Analysis"]["CohesionThreshold"]
        return metric_value > threshold
    
    # CMA0007 - Class Coupling Analysis
    if diagnostic_id == "CMA0007" or metric_name == "class_coupling":
        threshold = THRESHOLDS["ClassCouplingAnalysis"]["MaximumClassCoupling"]
        return metric_value > threshold
    
    # If we can't determine the threshold, include it
    return True

def _count_methods_and_classes(diagnostics: list) -> tuple[int, int]:
    """
    Count unique methods and classes from the diagnostic list.
    Returns (method_count, class_count)
    """
    methods = set()
    classes = set()
    
    for diagnostic in diagnostics:
        symbol = diagnostic.get("symbol")
        if not symbol:
            continue
        
        diagnostic_id = diagnostic.get("diagnostic_id")
        
        # LCOM4 and LCOM5 are class-level diagnostics
        if diagnostic_id in ("CMA0003", "CMA0004"):
            classes.add(symbol)
        else:
            methods.add(symbol)
    
    return len(methods), len(classes)
