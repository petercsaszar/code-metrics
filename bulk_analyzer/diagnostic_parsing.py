"""
diagnostic_parsing.py

Import-safe (standard-library only) helpers that turn CodeMetricsAnalyzer XML
output into per-diagnostic records: message parsing, XML parsing, threshold
filtering and entity counting.

These functions were extracted *verbatim* from ``method_analyzer.py`` so that
they can be unit-tested without a GitLab ``config.yml`` or GitPython.
``method_analyzer`` re-exports every name below, so existing imports keep working.
"""

import json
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
    ("bumpy_road_score",       re.compile(r"Method '([^']+)' has a high bumpy road score \((-?[\d.]+)\)")),
    # CMA0002 – FPC:               "Method 'X' has N parameters, which exceeds the defined threshold of M"
    ("parameter_count",        re.compile(r"Method '([^']+)' has (\d+) parameters")),
    # CMA0005 – Maintainability:   "Method 'X' has a low maintainability index (45.67)"
    ("maintainability_index",  re.compile(r"Method '([^']+)' has a low maintainability index \((-?[\d.]+)\)")),
    # CMA0006 – Cyclomatic:        "Method 'X' has a high cyclomatic complexity (8)"
    ("cyclomatic_complexity",  re.compile(r"Method '([^']+)' has a high cyclomatic complexity \((-?[\d.]+)\)")),
    # CMA0003 – LCOM4 (class):     "Class 'X' has a high LCOM4 score (6 components)"
    ("lcom4_score",            re.compile(r"Class '([^']+)' has a high LCOM4 score \((-?[\d.]+)(?: components)?\)")),
    # CMA0004 – LCOM5 (class):     "Class 'X' has a high LCOM5 score (0.75)"
    ("lcom5_score",            re.compile(r"Class '([^']+)' has a high LCOM5 score \((-?[\d.]+)\)")),
    # CMA0007 – ClassCoupling:     "'X' has a high class coupling value (12)"
    ("class_coupling",         re.compile(r"'([^']+)' has a high class coupling value \((-?[\d.]+)\)")),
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

            if metric_value is None and diag_id in KNOWN_DIAGNOSTIC_IDS:
                # Never lose a metric value silently: the message format has probably changed.
                logger.warning(
                    "Could not parse metric value of %s from message %r (%s)", diag_id, message, xml_path
                )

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
# Single authoritative threshold configuration: the analyzer's own appsettings.json. The Python pipeline no longer
# carries a divergent copy (the former literals 5/4/0.3/7/65/5/21 differed from the analyzer's 2/4/0.5/4/65/6/15).
# Since analyzer 1.1.0 every XML/JSON export embeds the configuration that was actually applied and that is what
# filtering uses; this file is only the fallback for legacy XML without an embedded <Configuration>.
AUTHORITATIVE_APPSETTINGS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "CodeMetricsAnalyzer", "CodeMetricsAnalyzer", "appsettings.json")


class ThresholdConfigError(RuntimeError):
    """No authoritative threshold configuration is available (refuses to guess)."""


def load_authoritative_thresholds(path: str | None = None) -> dict:
    path = path or os.environ.get("CMA_APPSETTINGS") or AUTHORITATIVE_APPSETTINGS
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise ThresholdConfigError(
            f"no <Configuration> in the analyzer output and cannot read {path}: {exc}. "
            "Re-run with analyzer >= 1.1.0 or set CMA_APPSETTINGS to the appsettings.json used for the run.") from exc


try:
    THRESHOLDS = load_authoritative_thresholds()
except ThresholdConfigError:
    THRESHOLDS = None   # filtering legacy XML then raises instead of silently using other numbers

# Diagnostics emitted by CodeMetricsAnalyzer (see DiagnosticIdentifiers.cs)
KNOWN_DIAGNOSTIC_IDS = frozenset(f"CMA000{i}" for i in range(1, 8))

# Class-level diagnostics (LCOM4, LCOM5, Class Coupling); everything else is method-level.
CLASS_LEVEL_DIAGNOSTIC_IDS = frozenset({"CMA0003", "CMA0004", "CMA0007"})

_WARNED_WITHOUT_CONFIGURATION: set = set()


def read_xml_thresholds(xml_path: str) -> dict | None:
    """
    Return the effective analyzer configuration recorded in an analyzer XML export
    (``<Configuration><Section Setting="value" .../></Configuration>``) as
    ``{section: {setting: number}}``, or ``None`` if the file has no such element
    (exports produced by analyzer versions before 1.1.0) or cannot be read.
    """
    try:
        root = ET.parse(xml_path).getroot()
    except (ET.ParseError, OSError):
        return None

    configuration = root.find("Configuration")
    if configuration is None:
        return None

    thresholds: dict = {}
    for section in configuration:
        values = {}
        for key, raw in section.attrib.items():
            try:
                values[key] = float(raw) if "." in raw else int(raw)
            except ValueError:
                continue
        thresholds[section.tag] = values
    return thresholds


def _passes_threshold(diagnostic: dict, thresholds: dict | None = None) -> bool:
    """
    Check if a diagnostic passes the configured thresholds.
    Returns True if the diagnostic should be included (i.e., it violates the threshold).

    ``thresholds`` is the configuration the analyzer actually applied (see
    :func:`read_xml_thresholds`); when omitted the module-level ``THRESHOLDS`` are used.
    Comparison semantics mirror the C# analyzers: a diagnostic is a violation iff
    value > threshold (Maintainability Index: value < threshold).
    """
    if thresholds is None:
        thresholds = THRESHOLDS if THRESHOLDS is not None else load_authoritative_thresholds()
    metric_name = diagnostic.get("metric_name")
    metric_value = diagnostic.get("metric_value")
    diagnostic_id = diagnostic.get("diagnostic_id")
    
    if metric_value is None or metric_name is None:
        # If we can't parse the metric, include it by default
        return True
    
    # CMA0001 - Bumpy Road Analysis
    if diagnostic_id == "CMA0001" or metric_name == "bumpy_road_score":
        threshold = thresholds["BumpyRoadAnalysis"]["BumpynessThreshold"]
        return metric_value > threshold
    
    # CMA0002 - Function Parameter Count Analysis
    if diagnostic_id == "CMA0002" or metric_name == "parameter_count":
        threshold = thresholds["FunctionParameterCountAnalysis"]["ParameterCountThreshold"]
        return metric_value > threshold
    
    # CMA0005 - Maintainability Index Analysis
    if diagnostic_id == "CMA0005" or metric_name == "maintainability_index":
        threshold = thresholds["MaintainabilityIndexAnalysis"]["MinimumMaintainabilityIndex"]
        return metric_value < threshold
    
    # CMA0006 - Cyclomatic Complexity Analysis
    if diagnostic_id == "CMA0006" or metric_name == "cyclomatic_complexity":
        threshold = thresholds["CyclomaticComplexityAnalysis"]["MaximumComplexity"]
        return metric_value > threshold
    
    # CMA0003 - LCOM4 Analysis
    if diagnostic_id == "CMA0003" or metric_name == "lcom4_score":
        threshold = thresholds["LCOM4Analysis"]["CohesionThreshold"]
        return metric_value > threshold
    
    # CMA0004 - LCOM5 Analysis
    if diagnostic_id == "CMA0004" or metric_name == "lcom5_score":
        threshold = thresholds["LCOM5Analysis"]["CohesionThreshold"]
        return metric_value > threshold
    
    # CMA0007 - Class Coupling Analysis
    if diagnostic_id == "CMA0007" or metric_name == "class_coupling":
        threshold = thresholds["ClassCouplingAnalysis"]["MaximumClassCoupling"]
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
        
        # LCOM4, LCOM5 and Class Coupling are class-level diagnostics
        if diagnostic_id in CLASS_LEVEL_DIAGNOSTIC_IDS:
            classes.add(symbol)
        else:
            methods.add(symbol)
    
    return len(methods), len(classes)
