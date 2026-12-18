"""Compare two CodeMetricsAnalyzer XML exports produced on the SAME source tree by two analyzer versions.

Usage: python3 compare_tool_outputs.py baseline.xml corrected.xml
Entities are matched on (diagnostic id, file, line, symbol); thresholds must have been set to
'emit everything' for both runs so that every metric value is present.
"""
import collections
import re
import statistics
import sys
import xml.etree.ElementTree as ET

KEY_RE = re.compile(r"(?:Method|Class) '([^']+)'|'([^']+)'")
VAL_RE = re.compile(r"\((-?[\d.]+)(?: components)?\)|has (\d+) parameters")


def load(path):
    out = {}
    for d in ET.parse(path).getroot().iter("Diagnostic"):
        message = d.findtext("Message")
        if message is None:
            continue
        loc = d.find("Location")
        symbol = KEY_RE.match(message).group(0)
        value = VAL_RE.search(message)
        out[(d.get("Id"), d.findtext("FilePath").rsplit("/", 1)[-1], int(loc.get("Line")), symbol)] = float(value.group(1) or value.group(2))
    return out


def main(old_path, new_path):
    old, new = load(old_path), load(new_path)
    print(f"entities with a value: baseline {len(old)}, corrected {len(new)}")
    table = collections.defaultdict(lambda: [0, 0, 0, 0])
    for key in set(old) | set(new):
        row = table[key[0]]
        if key in old and key in new:
            row[0] += 1
            row[1] += old[key] != new[key]
        elif key in old:
            row[2] += 1
        else:
            row[3] += 1
    print("\n| Diagnostic | entities in both | value changed | only baseline | only corrected |\n|---|---:|---:|---:|---:|")
    for diag_id, r in sorted(table.items()):
        print(f"| {diag_id} | {r[0]} | {r[1]} | {r[2]} | {r[3]} |")
    print("\nLargest changes per diagnostic:")
    for diag_id in sorted({k[0] for k in old if k in new and old[k] != new[k]}):
        changed = [(k, old[k], new[k]) for k in old if k in new and k[0] == diag_id and old[k] != new[k]]
        ratios = [n / o for _, o, n in changed if o]
        print(f"- {diag_id}: {len(changed)} changed, median new/old = {statistics.median(ratios):.2f}")
        for k, o, n in sorted(changed, key=lambda t: -abs(t[2] - t[1]))[:3]:
            print(f"    {k[3]} ({k[1]}): {o} -> {n}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
