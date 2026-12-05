"""Fixed content the MockProvider 'generates'. This is scripted, not reasoned.

It exists so the framework (planning, execution, verification, memory, recovery,
evolution) can be exercised deterministically without a language model.
"""

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def meal_plan_markdown() -> str:
    lines = ["# Weekly Meal Plan", "", "**Week of:** ____________  ", "**Household size:** ____  ",
             "**Dietary notes:** ____________", "",
             "## How to use this template",
             "1. Fill in each meal slot for the week.",
             "2. Copy ingredients you do not have into the grocery list.",
             "3. Mark prep tasks you can batch on the weekend.", ""]
    for day in DAYS:
        lines += [f"## {day}", "", "| Meal | Dish | Key ingredients | Prep time |", "|---|---|---|---|",
                  "| Breakfast | | | |", "| Lunch | | | |", "| Dinner | | | |", "| Snacks | | | |", ""]
    lines += ["## Grocery List", "", "| Item | Quantity | Category | Have it? |", "|---|---|---|---|",
              "| | | Produce | [ ] |", "| | | Protein | [ ] |", "| | | Dairy | [ ] |", "| | | Pantry | [ ] |", "",
              "## Prep Plan", "", "- [ ] ", "- [ ] ", "",
              "## Notes", "", "- Leftovers to use:", "- Meals to repeat next week:", ""]
    return "\n".join(lines)


CSV_STATS_CODE = r'''#!/usr/bin/env python3
"""csv_stats - summary statistics for a CSV file.

Usage: python csv_stats.py <file.csv> [--output summary.json] [--skip-invalid]

Numeric columns: count, missing, mean, median, min, max, stdev, sum.
Other columns: count, missing, unique values, top-5 most frequent values.
Exit codes: 0 ok, 2 input file not found, 3 invalid/malformed CSV.
"""
import argparse
import csv
import json
import statistics
import sys


def summarize(path, skip_invalid=False):
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        try:
            header = [h.strip() for h in next(reader)]
        except StopIteration:
            raise ValueError("CSV file is empty")
        if not header or any(h == "" for h in header):
            raise ValueError("CSV header has empty column names")
        rows, skipped = [], []
        for lineno, row in enumerate(reader, start=2):
            if not row or all(not c.strip() for c in row):
                continue
            if len(row) != len(header):
                msg = f"Malformed row at line {lineno}: expected {len(header)} fields, got {len(row)}"
                if skip_invalid:
                    skipped.append(msg)
                    continue
                raise ValueError(msg)
            rows.append([c.strip() for c in row])
    columns = {}
    for i, name in enumerate(header):
        values = [r[i] for r in rows if r[i] != ""]
        nums, numeric = [], bool(values)
        for v in values:
            try:
                nums.append(float(v))
            except ValueError:
                numeric = False
                break
        missing = len(rows) - len(values)
        if numeric:
            columns[name] = {
                "type": "numeric", "count": len(nums), "missing": missing,
                "mean": round(statistics.fmean(nums), 6), "median": statistics.median(nums),
                "min": min(nums), "max": max(nums),
                "stdev": round(statistics.stdev(nums), 6) if len(nums) > 1 else 0.0,
                "sum": round(sum(nums), 6),
            }
        else:
            counts = {}
            for v in values:
                counts[v] = counts.get(v, 0) + 1
            top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
            columns[name] = {"type": "categorical", "count": len(values), "missing": missing,
                             "unique": len(counts), "top": top}
    return {"file": path, "rows": len(rows), "columns": columns, "skipped_rows": skipped}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Summary statistics for a CSV file")
    parser.add_argument("csv_path")
    parser.add_argument("--output", help="also write the JSON summary to this path")
    parser.add_argument("--skip-invalid", action="store_true", help="skip malformed rows instead of failing")
    args = parser.parse_args(argv)
    try:
        result = summarize(args.csv_path, args.skip_invalid)
    except FileNotFoundError:
        print(f"error: input file not found: {args.csv_path}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"error: {exc}. Re-run with --skip-invalid to skip malformed rows.", file=sys.stderr)
        return 3
    text = json.dumps(result, indent=2)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''

CSV_STATS_TEST = r'''"""Black-box tests for csv_stats.py (run: python test_csv_stats.py)."""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "csv_stats.py")


def run(*args):
    return subprocess.run([sys.executable, "-I", TOOL, *args], capture_output=True, text=True, cwd=HERE)


def write(name, text):
    path = os.path.join(HERE, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def test_numeric_and_categorical():
    r = run(write("t_basic.csv", "name,qty,price\na,1,2.5\nb,3,3.5\na,5,\n"))
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout)
    assert d["rows"] == 3
    q = d["columns"]["qty"]
    assert q["type"] == "numeric" and q["mean"] == 3 and q["min"] == 1 and q["max"] == 5 and q["median"] == 3
    assert d["columns"]["price"]["missing"] == 1
    assert d["columns"]["name"]["type"] == "categorical" and d["columns"]["name"]["unique"] == 2


def test_malformed_rejected_then_skipped():
    p = write("t_bad.csv", "a,b\n1,2\n3\n5,6\n")
    r = run(p)
    assert r.returncode == 3 and "Malformed row at line 3" in r.stderr
    r = run(p, "--skip-invalid")
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout)
    assert d["rows"] == 2 and len(d["skipped_rows"]) == 1


def test_missing_file_and_empty_file():
    assert run(os.path.join(HERE, "does_not_exist.csv")).returncode == 2
    assert run(write("t_empty.csv", "")).returncode == 3


def test_output_file():
    out = os.path.join(HERE, "t_out.json")
    r = run(write("t_o.csv", "x\n1\n2\n"), "--output", out)
    assert r.returncode == 0 and json.load(open(out))["columns"]["x"]["sum"] == 3


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests passed")
'''

SAMPLE_CSV = """region,units,unit_price,channel
north,12,9.5,online
south,7,11.0,retail
east,15,9.5,online
west,3,14.25,retail
north,9,10.0,online
south,11,9.75,online
"""

SKILL_DOC = """# Skill: csv_stats

**Purpose:** compute summary statistics for a CSV file.

## Usage
`python csv_stats.py <file.csv> [--output summary.json] [--skip-invalid]`

## Capabilities
- Numeric column statistics: count, missing, mean, median, min, max, stdev, sum
- Categorical column profile: count, missing, unique, top-5 values
- Optional skipping of malformed rows (wrong field count) with a report of what was skipped
- JSON output to stdout and optionally to a file

## Limitations
- Loads the whole file into memory (not for multi-GB files)
- Assumes a header row and comma delimiter, UTF-8 encoding
- A column is numeric only if every non-empty value parses as a float
- No date/time detection, no grouping or cross-column statistics

## Validation
Black-box tests in `test_csv_stats.py`: numeric/categorical stats, malformed rows (reject and skip),
missing file, empty file, output file.
"""
