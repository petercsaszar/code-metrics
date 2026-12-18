"""Summarise a .trx file as a Markdown table grouped by test method (pass/fail counts + first failure message).

Usage: python3 trx_summary.py results.trx [only-substring]
"""
import collections
import sys
import xml.etree.ElementTree as ET

NS = {"t": "http://microsoft.com/schemas/VisualStudio/TeamTest/2010"}


def main(path, only=""):
    root = ET.parse(path).getroot()
    groups = collections.OrderedDict()
    totals = collections.Counter()
    for r in root.findall(".//t:UnitTestResult", NS):
        outcome = r.get("outcome")
        totals[outcome] += 1
        base = r.get("testName").split("(")[0].replace("CodeMetricsAnalyzer.Analyzers.Tests.", "")
        g = groups.setdefault(base, {"Passed": 0, "Failed": 0, "msg": ""})
        g["Passed" if outcome == "Passed" else "Failed"] += 1
        if outcome == "Failed" and not g["msg"]:
            m = r.find(".//t:Message", NS)
            text = " ".join((m.text or "").split())[:110] if m is not None else ""
            g["msg"] = text.replace("|", "/")
    print(f"Total {sum(totals.values())}: " + ", ".join(f"{k} {v}" for k, v in sorted(totals.items())) + "\n")
    print("| Test | Passed | Failed | First failure |\n|---|---:|---:|---|")
    for name, g in groups.items():
        if only in name and (only or g["Failed"]):
            print(f"| `{name}` | {g['Passed']} | {g['Failed']} | {g['msg']} |")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "")
