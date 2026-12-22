"""Prepare thesis experiments without modifying the source images."""
import argparse
import csv
import hashlib
import json
import platform
import re
from collections import defaultdict
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEIGHTS = ["yolov8n.pt", "yolov8s.pt", "yolov10n.pt", "yolo11n.pt", "md_v5a.0.0.pt"]
LABELS = ["cycle_id", "period", "animal", "image1", "image2", "image3"]


def write(path, fields, rows=()):
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(fields)
        writer.writerows(rows)


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def inventory(folder):
    groups = defaultdict(lambda: defaultdict(list))
    issues = []
    for p in sorted(folder.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
            continue
        rel = p.relative_to(folder)
        # KD6_20260506071547_0011_1 changes timestamp between frames.
        m = re.fullmatch(r"(KD[^_]+)_(\d{14})_(\d+)_([123])", p.stem, re.I)
        if m:
            name = f"{m[1]}_{m[2][:8]}_{m[3]}"
            index = m[4]
        else:
            m = re.fullmatch(r"(KD.+)-([123])", p.stem, re.I)
            if not m:
                issues.append([rel.as_posix(), "unknown_name"])
                continue
            name, index = m.groups()
        groups[(rel.parent / name).as_posix()][index].append(rel.as_posix())

    rows = []
    for key, frames in sorted(groups.items()):
        if all(len(frames.get(i, [])) == 1 for i in "123"):
            rows.append([key, "", "", *(frames[i][0] for i in "123")])
        else:
            for paths in frames.values():
                issues.extend([p, "missing_or_duplicate_frame"] for p in paths)
    return rows, issues


def init(images, weights, out):
    if images and not images.is_dir():
        raise ValueError(f"画像フォルダがありません {images}")
    if images and out.resolve().is_relative_to(images.resolve()):
        raise ValueError("出力先は画像フォルダの外に置いてください")
    out.mkdir(parents=True)
    for name in ["power", "latency", "scores"]:
        (out / name).mkdir()
    packages = {}
    for package in ["torch", "torchvision", "ultralytics", "PytorchWildlife"]:
        try:
            packages[package] = version(package)
        except PackageNotFoundError:
            packages[package] = None
    meta = dict(prepared_at=datetime.now().astimezone().isoformat(),
                os=platform.platform(), cpu=platform.processor(), python=platform.python_version(),
                packages=packages, images=str(images.resolve()) if images else None,
                weights_dir=str(weights.resolve()), gpu=None, md_v6_variant=None,
                sha256={w: sha(weights / w) if (weights / w).is_file() else None for w in WEIGHTS})
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf8")
    rows, issues = inventory(images) if images else ([], [])
    write(out / "labels.csv", LABELS, rows)
    write(out / "review.csv", ["path", "reason"], issues)
    write(out / "power/ppk2.csv",
          "trial,state,segment,voltage_V,duration_s,mean_mA,peak_mA,charge_mC,energy_mWh,raw_file,notes".split(","),
          [["idle01", "idle", "full"]] + [[f"{s}{i:02}", s, "full"] for s in ("day", "night") for i in range(1, 11)])
    write(out / "power/ratings.csv", ["device", "V", "A", "W", "source", "notes"],
          [["Pi 4B"], ["Aterm HT100LN"]])
    write(out / "latency/trials.csv",
          ("phase,trial,cycle_id,status,cap_start_ms,cap_end_ms,wifi_ms,upload_start_ms,upload_end_ms,"
           "edge_ack_unix_ms,notify_enqueue_unix_ms,edge_save_ms,edge_infer_ms,edge_forward_ms,"
           "cloud_save_ms,cloud_infer_ms,species_done_unix_ms,edge_offset_ms,cloud_offset_ms,notes").split(","),
          [[phase, i] for phase, n in [("warmup", 2), ("measure", 20)] for i in range(1, n + 1)])
    for name in ["edge", "cloud_md"]:
        write(out / f"scores/{name}_raw_scores.template.csv",
              ["cycle_id", "frame", "model", "animal_score", "inference_ms"])
    print(out, f"候補 {len(rows)} 組 / 要確認 {len(issues)} 枚")
    print("未検出の重み", [k for k, v in meta["sha256"].items() if not v])


def check(images, out):
    rows, issues = inventory(images)
    if not rows or issues:
        raise ValueError(f"候補 {len(rows)} 組 / 要確認 {len(issues)} 枚。入力画像を確認してください")
    expected = {r[0]: r[3:] for r in rows}
    groups = defaultdict(list)
    master = []
    with (out / "labels.csv").open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != LABELS:
            raise ValueError("labels.csv の列名が不正です")
        for line, r in enumerate(reader, 2):
            key, period, y = r["cycle_id"], r["period"], r["animal"]
            paths = [r[f"image{i}"] for i in "123"]
            if expected.pop(key, None) != paths or None in r:
                raise ValueError(f"{line}行目で画像不一致または重複")
            if period not in ("day", "night") or y not in ("0", "1"):
                raise ValueError(f"{line}行目の period または animal を確認してください")
            cycle = []
            for i, path in enumerate(paths, 1):
                size = (images / path).stat().st_size
                if not size:
                    raise ValueError(f"空ファイル {path}")
                cycle.append([key, period, y, i, path, size])
            master.extend(cycle)
            groups[period, y].append(cycle)
    if expected:
        raise ValueError(f"ラベル未登録 {len(expected)} 組")
    fields = ["cycle_id", "period", "animal", "frame", "path", "bytes"]
    dest = out / datetime.now().strftime("checked_%Y%m%d_%H%M%S_%f")
    dest.mkdir()
    write(dest / "kiso_ground_truth_cycles.csv", fields, master)
    # Round robin across strata, deterministic even if labels.csv is reordered.
    pools = [sorted(groups[k], key=lambda c: hashlib.sha256(c[0][0].encode()).digest())
             for k in sorted(groups)]
    sample = []
    while len(sample) < min(90, len(master)):
        for pool in pools:
            if pool and len(sample) < 90:
                sample.extend(pool.pop())
    write(dest / "pi_sample.csv", fields, sample)
    counts = []
    for period in ["day", "night", "all"]:
        subset = [r for r in master if period == "all" or r[1] == period]
        positive = sum(int(r[2]) for r in subset) // 3
        counts.append([period, len(subset)//3, positive, len(subset)//3-positive,
                       len(subset), sum(r[-1] for r in subset)])
    write(dest / "counts.csv", ["period", "cycles", "positive", "negative", "images", "bytes"], counts)
    print(dest, counts)
    if len(groups) < 4 or len(sample) < 90:
        print("注意: 昼夜×正負の不足、または30組未満です")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "check"])
    parser.add_argument("--images", type=Path)
    parser.add_argument("--weights", type=Path, default=Path.cwd())
    parser.add_argument("--run", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "init":
            init(args.images, args.weights, args.run or ROOT / "runs" / datetime.now().strftime("%Y%m%d_%H%M%S"))
        elif args.images and args.run:
            check(args.images, args.run)
        else:
            parser.error("check には --images と --run が必要です")
    except (ValueError, OSError) as e:
        parser.error(str(e))
