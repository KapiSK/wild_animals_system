"""Event-based wildlife statistics; independent of the inference runtime."""
import csv
import io
import json
import logging
import os
import re
import threading
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from pydantic import BaseModel, Field, field_validator
try:
    from .species_classifier import accepted_species
    from .species_jobs import read_results
except ImportError:
    from species_classifier import accepted_species
    from species_jobs import read_results

JST = timezone(timedelta(hours=9))
UNKNOWN = "未分類の動物"


class Annotation(BaseModel):
    species: list[str] = Field(default_factory=list, max_length=12)
    note: str = Field(default="", max_length=1000)

    @field_validator("species")
    @classmethod
    def clean_species(cls, values):
        result = sorted(set(v.strip() for v in values if v.strip()))
        if any(len(v) > 40 or any(ord(c) < 32 for c in v) for v in result):
            raise ValueError("種名は40文字以内で入力してください")
        return result


def event_time(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("/", "-").replace("Z", "+00:00"))
        return parsed.replace(tzinfo=JST) if parsed.tzinfo is None else parsed.astimezone(JST)
    except (ValueError, TypeError):
        return None


class Observations:
    def __init__(self, metadata_dir, annotation_dir):
        self.metadata_dir = Path(metadata_dir)
        self.annotation_dir = Path(annotation_dir)
        self.lock = threading.Lock()

    @staticmethod
    def valid_id(value):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
            raise HTTPException(400, "Invalid camera or event ID")
        return value

    def annotation_path(self, camera, event):
        return self.annotation_dir / self.valid_id(camera) / (self.valid_id(event) + ".json")

    def read(self, principal, include_ai=True):
        rows = []
        skipped = 0
        allowed = set(principal.get("allowed_cameras") or [])
        for path in sorted(self.metadata_dir.glob("*/*.json")):
            camera, event = path.parent.name, path.stem
            if principal.get("role") != "admin" and camera not in allowed:
                continue
            try:
                meta = json.loads(path.read_text(encoding="utf-8"))
                annotation_path = self.annotation_path(camera, event)
                annotation = Annotation.model_validate_json(annotation_path.read_text(encoding="utf-8")) if annotation_path.exists() else Annotation()
                labels = meta.get("labels") or []
                if not isinstance(labels, list):
                    raise ValueError("Invalid labels")
                animal = bool(annotation.species) or any(str(label).lower() in ("animal", "animals", "動物") for label in labels)
                predictions = dict(meta.get("speciesnet") or {})
                predictions.update(read_results(self.metadata_dir, camera, event))
                ai_species = accepted_species({'speciesnet': predictions})
                effective_species = annotation.species or (ai_species if include_ai else [])
                # One row per camera/event, never one row per frame or bounding box.
                when = event_time(meta.get("cycle_time"))
                rows.append({"camera_id": camera, "event_id": event,
                             "time": when.isoformat() if when else None,
                             "animal": animal, "species": effective_species or ([UNKNOWN] if animal else []),
                             "species_source": "manual" if annotation.species else "ai" if include_ai and ai_species else "unknown",
                             "ai_species": ai_species, "speciesnet": predictions,
                             "reviewed": bool(annotation.species), "note": annotation.note})
            except (OSError, ValueError, TypeError, AttributeError, HTTPException):
                skipped += 1
                logging.getLogger(__name__).warning("Skipping unreadable observation: %s", path.name)
        return rows, skipped

    def save(self, camera, event, value, username):
        destination = self.annotation_path(camera, event)
        if not (self.metadata_dir / camera / (event + ".json")).is_file():
            raise HTTPException(404, "Event not found")
        data = value.model_dump()
        data.update(updated_by=username, updated_at=datetime.now(JST).isoformat())
        with self.lock:
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary = destination.with_suffix(".tmp")
            with temporary.open("w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, destination)


def summarize(rows, start=None, end=None, camera="", species=""):
    if start and end and start > end:
        raise HTTPException(400, "開始日は終了日以前にしてください")
    if start and end and (end - start).days > 3660:
        raise HTTPException(400, "期間は10年以内にしてください")
    selected = []
    for row in rows:
        when = event_time(row["time"])
        if camera and row["camera_id"] != camera:
            continue
        if species and species not in row["species"]:
            continue
        if (start or end) and not when:
            continue
        if start and when.date() < start or end and when.date() > end:
            continue
        selected.append(row)
    animals = [r for r in selected if r["animal"]]
    species_counts, cameras, daily, hourly, weekdays = Counter(), Counter(), Counter(), Counter(), Counter()
    for row in animals:
        species_counts.update(set(row["species"]))
        cameras.update([row["camera_id"]])
        when = event_time(row["time"])
        if when:
            daily.update([when.date().isoformat()])
            hourly.update([when.hour])
            weekdays.update([when.weekday()])
    if start and end:
        for offset in range((end-start).days + 1):
            daily.setdefault((start + timedelta(days=offset)).isoformat(), 0)
    def ranking(counts):
        return [{"label": key, "count": value} for key, value in counts.most_common()]
    return {"summary": {"events": len(selected), "animal_events": len(animals),
                         "species": len(set(species_counts) - {UNKNOWN}), "cameras": len(cameras),
                         "unclassified": sum(UNKNOWN in r["species"] for r in animals),
                         "ai_events": sum(r.get("species_source") == "ai" for r in animals),
                         "unknown_time": sum(r["time"] is None for r in selected)},
            "species": ranking(species_counts), "cameras": ranking(cameras),
            "daily": [{"label": key, "count": daily[key]} for key in sorted(daily)],
            "hourly": [{"label": f"{hour:02}:00", "count": hourly[hour]} for hour in range(24)],
            "weekdays": [{"label": label, "count": weekdays[i]} for i, label in enumerate("月火水木金土日")],
            "events": sorted(selected, key=lambda r: (r["time"] or "", r["camera_id"], r["event_id"]), reverse=True)}


def csv_cell(value):
    value = str(value)
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def install_observation_routes(app, metadata_dir, verify_credentials, verify_admin, security, get_optional_principal):
    store = Observations(metadata_dir, Path(metadata_dir).parent / "observation_annotations")

    def query(start: date | None = None, end: date | None = None, camera: str = "", species: str = "",
              include_ai: bool = True,
              principal: dict = Depends(verify_credentials)):
        rows, skipped = store.read(principal, include_ai=include_ai)
        result = summarize(rows, start, end, camera, species)
        result["options"] = {"cameras": sorted({r["camera_id"] for r in rows}),
                             "species": sorted({s for r in rows for s in r["species"]})}
        result["viewer"] = {"role": principal.get("role"), "username": principal.get("username")}
        result["skipped"] = skipped
        return result

    @app.get("/dashboard")
    def dashboard(request: Request, credentials=Depends(security)):
        if not get_optional_principal(request, credentials):
            return RedirectResponse("/login", status_code=303)
        return FileResponse(Path(__file__).parent / "ui" / "dashboard.html")

    @app.get("/api/statistics")
    def statistics(page: int = Query(1, ge=1), page_size: int = Query(24, ge=1, le=100), result=Depends(query)):
        result["total"] = len(result["events"])
        result["events"] = result["events"][(page-1)*page_size:page*page_size]
        result["page"] = page
        return result

    @app.get("/api/statistics/export")
    def export(result=Depends(query)):
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["地点（カメラID）", "イベントID", "日時（JST）", "動物あり", "動物種", "種名確認済み", "分類元", "AI推定種", "メモ"])
        for row in result["events"]:
            writer.writerow([csv_cell(row[key]) for key in ("camera_id", "event_id", "time", "animal")] +
                            [csv_cell(" / ".join(row["species"])), row["reviewed"], row["species_source"],
                             csv_cell(" / ".join(row["ai_species"])), csv_cell(row["note"])])
        return Response("\ufeff" + output.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="wildlife-observations.csv"'})

    @app.put("/api/observations/{camera}/{event}")
    def annotate(camera: str, event: str, value: Annotation, principal=Depends(verify_admin)):
        store.save(camera, event, value, principal.get("username", ""))
        return {"status": "ok"}
