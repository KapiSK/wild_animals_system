"""Check both MegaDetector-reference cycle summaries without modifying data."""
import argparse
import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path

DATA = Path(__file__).resolve().parents[4] / "docs" / "修士論文" / "data"


def check(row):
    images, total, positive, sent, tp, fn, fp, tn = (
        int(row[k]) for k in (
            "Total_Images", "Total_Cycles", "MD_Positive_Cycles",
            "YOLO_Detected_Cycles", "TP_Cycles", "FN_Cycles (Missed)",
            "FP_Cycles (Over)", "TN_Cycles"))
    if min(tp, fn, fp, tn) < 0 or not 0 < positive <= total <= images:
        raise ValueError("invalid counts or undefined denominator")
    if (tp + fn, tp + fp, tp + fn + fp + tn) != (positive, sent, total):
        raise ValueError("confusion matrix disagrees with cycle totals")
    recall = Decimal(100 * tp) / positive
    for key, expected in (("Recall (%)", recall), ("Miss_Rate (%)", 100 - recall)):
        if abs(Decimal(row[key]) - expected) > Decimal("0.005"):
            raise ValueError(f"{key} expected {expected}, got {row[key]}")
    reduction = Decimal(100 * (total - sent)) / total
    return (f"images={images} cycles={total} sent={sent} reduction={reduction:.4f}% "
            f"MD recall={tp}/{positive} ({recall:.4f}%)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="yolov8n.pt")
    parser.add_argument("--threshold", type=Decimal, default=Decimal("0.05"))
    args = parser.parse_args()
    errors = 0
    for period in ("day", "night"):
        path = DATA / f"benchmark_summary_{period}.csv"
        count = matched = 0
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = csv.DictReader(stream)
            for row in rows:
                count += 1
                try:
                    result = check(row)
                    if row["Model"] == args.model and Decimal(row["Threshold"]) == args.threshold:
                        matched += 1
                        print(f"{path.name}:{rows.line_num} {result}")
                except (KeyError, ValueError, TypeError, InvalidOperation) as exc:
                    print(f"{path.name}:{rows.line_num} ERROR {exc}")
                    errors += 1
        print(f"{period}: checked={count} matched={matched}")
        if not matched:
            errors += 1
    return int(errors > 0)


if __name__ == "__main__":
    raise SystemExit(main())
