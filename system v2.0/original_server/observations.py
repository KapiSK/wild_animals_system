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
from typing import Literal
from urllib.parse import quote

from fastapi import Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from pydantic import BaseModel, Field, field_validator, model_validator
try:
    from .species_classifier import accepted_species
    from .species_jobs import read_results
except ImportError:
    from species_classifier import accepted_species
    from species_jobs import read_results

from original_server.taxonomy_groups import enrich_result, accepted_groups, manual_groups, GROUP_RULE_VERSION

JST = timezone(timedelta(hours=9))
UNKNOWN = "未分類の動物"


class Annotation(BaseModel):
    review_status: Literal['auto', 'species', 'no_animal', 'unknown'] = 'auto'
    species: list[str] = Field(default_factory=list, max_length=12)
    note: str = Field(default="", max_length=1000)

    @field_validator("species")
    @classmethod
    def clean_species(cls, values):
        result = sorted(set(v.strip() for v in values if v.strip()))
        if any(len(v) > 40 or any(ord(c) < 32 for c in v) for v in result):
            raise ValueError("種名は40文字以内で入力してください")
        return result

    @model_validator(mode='after')
    def consistent_review(self):
        if self.review_status == 'species' and not self.species:
            raise ValueError('確認した動物種を入力してください')
        if self.review_status in ('no_animal', 'unknown') and self.species:
            raise ValueError('この確認結果には種名を指定できません')
        return self


def classification_state(predictions):
    results = list(predictions.values())
    if not results:
        return 'not_run'
    states = {r.get('status') for r in results}
    if 'error' in states:
        return 'error'
    if 'pending' in states:
        return 'pending'
    if 'ok' in states:
        detections = [d for r in results for d in r.get('detections', [])]
        if any(d.get('accepted') for d in detections):
            return 'classified'
        if any(d.get('group_accepted') for d in detections):
            return 'group_classified'
        if any('geofence' in d.get('prediction_source', '') for d in detections):
            return 'geofenced'
        if any(d.get('candidates') and not d['candidates'][0].get('is_species') for d in detections):
            return 'higher_taxon'
        return 'low_score'
    if states == {'no_animals'}:
        return 'no_animals'
    if 'disabled' in states:
        return 'disabled'
    return 'not_run'


def image_urls(meta, camera):
    """Only emit images inside this authorized camera, never arbitrary metadata paths."""
    paths = [meta.get('best_image')] + list(meta.get('images') or [])
    result = []
    for path in paths:
        if not isinstance(path, str):
            continue
        parts = path.split('/')
        if len(parts) != 2 or parts[0] != camera or parts[1] in ('', '.', '..') or '\\' in path:
            continue
        url = '/images/raw/' + '/'.join(quote(p, safe='') for p in parts)
        if url not in result:
            result.append(url)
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
                annotation_data = json.loads(annotation_path.read_text(encoding="utf-8")) if annotation_path.exists() else {}
                annotation = Annotation.model_validate(annotation_data)
                labels = meta.get("labels") or []
                if not isinstance(labels, list):
                    raise ValueError("Invalid labels")
                animal = bool(annotation.species) or any(str(label).lower() in ("animal", "animals", "動物") for label in labels)
                predictions = read_results(self.metadata_dir, camera, event, meta.get("speciesnet") or {})
                predictions = {key: enrich_result(value) for key, value in predictions.items()}
                ai_groups = accepted_groups(predictions)
                groups = manual_groups(annotation.species) if annotation.species else (ai_groups if include_ai else [])
                ai_species = accepted_species({'speciesnet': predictions})
                effective_species = annotation.species or (ai_species if include_ai else [])
                reviewed = bool(annotation.species) or annotation.review_status != 'auto'
                if annotation.review_status == 'no_animal':
                    animal, effective_species, groups = False, [], []
                elif annotation.review_status == 'unknown':
                    animal, effective_species, groups = True, [], []
                # One row per camera/event, never one row per frame or bounding box.
                when = event_time(meta.get("cycle_time"))
                rows.append({"camera_id": camera, "event_id": event,
                             "time": when.isoformat() if when else None,
                             "is_test": bool(meta.get("is_test", False)),
                             "include_in_statistics": meta.get("include_in_statistics", not meta.get("is_test", False)),
                             "send_notification": meta.get("send_notification", True),
                             "person": "person" in labels, "person_images": list(meta.get("person_scores") or {}),
                             "animal": animal, "species": effective_species or ([UNKNOWN] if animal else []),
                             "species_source": "manual" if reviewed else "ai" if include_ai and (ai_species or ai_groups) else "unknown",
                             "ai_species": ai_species, "speciesnet": predictions,
                             "groups": groups or ([UNKNOWN] if animal else []), "ai_groups": ai_groups,
                             "group_rule_version": GROUP_RULE_VERSION,
                             "reviewed": reviewed, "review_status": annotation.review_status,
                             "reviewed_by": annotation_data.get('updated_by', ''),
                             "reviewed_at": annotation_data.get('updated_at', ''),
                             "review_count": len(annotation_data.get('history', [])),
                             "manual_species": annotation.species, "note": annotation.note,
                             "images": image_urls(meta, camera),
                             "classification_state": classification_state(predictions),
                             "receipt_state": ('complete' if meta['complete'] else 'partial') if 'complete' in meta else 'unknown',
                             "origin_cycle_id": meta.get('origin_cycle_id'),
                             "detected_images_count": meta.get('detected_images_count')})
            except (OSError, ValueError, TypeError, AttributeError, HTTPException):
                skipped += 1
                logging.getLogger(__name__).warning("Skipping unreadable observation: %s", path.name)
        return rows, skipped

    def save(self, camera, event, value, username):
        destination = self.annotation_path(camera, event)
        data = value.model_dump()
        data.update(updated_by=username, updated_at=datetime.now(JST).isoformat())
        with self.lock:
            if not (self.metadata_dir / camera / (event + ".json")).is_file():
                raise HTTPException(404, "Event not found")
            previous = json.loads(destination.read_text(encoding='utf-8')) if destination.exists() else {}
            history = list(previous.get('history', []))
            if previous and not history:
                history.append({k: previous[k] for k in ('review_status', 'species', 'note', 'updated_by', 'updated_at') if k in previous})
            # Preserve an exact pre-correction snapshot without modifying AI files.
            if 'original_inference' in previous:
                data['original_inference'] = previous['original_inference']
            else:
                metadata = json.loads((self.metadata_dir / camera / (event + '.json')).read_text(encoding='utf-8'))
                predictions = read_results(self.metadata_dir, camera, event, metadata.get('speciesnet') or {})
                data['original_inference'] = predictions
            history.append({k: data[k] for k in ('review_status', 'species', 'note', 'updated_by', 'updated_at')})
            data['history'] = history
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary = destination.with_suffix(".tmp")
            with temporary.open("w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, destination)


def summarize(rows, start=None, end=None, camera="", species="", grouping="species"):
    def labels(row):
        return row.get("groups", row["species"]) if grouping == "group" else row["species"]
    if start and end and start > end:
        raise HTTPException(400, "開始日は終了日以前にしてください")
    if start and end and (end - start).days > 3660:
        raise HTTPException(400, "期間は10年以内にしてください")
    selected = []
    for row in rows:
        when = event_time(row["time"])
        if camera and row["camera_id"] != camera:
            continue
        if species and species not in labels(row):
            continue
        if (start or end) and not when:
            continue
        if start and when.date() < start or end and when.date() > end:
            continue
        selected.append(row)
    animals = [r for r in selected if r["animal"]]
    species_counts, cameras, daily, hourly, weekdays = Counter(), Counter(), Counter(), Counter(), Counter()
    for row in animals:
        species_counts.update(set(labels(row)))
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
                         "unclassified": sum(UNKNOWN in labels(r) for r in animals),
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


def install_observation_routes(app, metadata_dir, verify_credentials, verify_admin, security, get_optional_principal,
                               notification_job=None):
    store = Observations(metadata_dir, Path(metadata_dir).parent / "observation_annotations")

    def query(start: date | None = None, end: date | None = None, camera: str = "", species: str = "",
              data_scope: Literal["production", "all", "test"] = "production",
              include_ai: bool = True, grouping: Literal["group", "species"] = "species",
              principal: dict = Depends(verify_credentials)):
        rows, skipped = store.read(principal, include_ai=include_ai)
        rows = [r for r in rows if data_scope == 'all' or
                (r['is_test'] if data_scope == 'test' else r['include_in_statistics'])]
        result = summarize(rows, start, end, camera, species, grouping)
        result['data_scope'] = data_scope
        result['classification_counts'] = dict(Counter(r['classification_state'] for r in result['events']))
        result["grouping"] = grouping
        result["options"] = {"cameras": sorted({r["camera_id"] for r in rows}),
                             "species": sorted({s for r in rows for s in (r["groups"] if grouping == "group" else r["species"])})}
        result["viewer"] = {"role": principal.get("role"), "username": principal.get("username")}
        result["skipped"] = skipped
        return result

    @app.get("/mobile")
    def mobile(request: Request, credentials=Depends(security)):
        if not get_optional_principal(request, credentials):
            return RedirectResponse("/login", status_code=303)
        return FileResponse(Path(__file__).parent / "ui" / "mobile.html",
                            headers={'Cache-Control': 'no-store'})

    @app.get("/dashboard")
    def dashboard(request: Request, credentials=Depends(security)):
        if not get_optional_principal(request, credentials):
            return RedirectResponse("/login", status_code=303)
        return FileResponse(Path(__file__).parent / "ui" / "dashboard.html")

    @app.get("/api/statistics")
    def statistics(page: int = Query(1, ge=1), page_size: int = Query(24, ge=1, le=100), result=Depends(query)):
        from original_server.camera_map import camera_display_names
        result['camera_names'] = camera_display_names(metadata_dir, result['options']['cameras'])
        result["total"] = len(result["events"])
        result["events"] = result["events"][(page-1)*page_size:page*page_size]
        for row in result['events']:
            row['notification_state'] = 'unknown' if row.get('send_notification', True) else 'suppressed'
            if notification_job:
                from original_server.species_jobs import classification_progress
                row['classification_progress'] = classification_progress(row, notification_job)
            if notification_job and row.get('origin_cycle_id') and row.get('send_notification', True):
                try:
                    job = notification_job('notify:' + row['origin_cycle_id'])
                    if job:
                        row['notification_state'] = ('sent' if job['state'] == 'done' else
                            'retry' if job.get('error') else 'sending' if job['state'] == 'working' else 'queued')
                    elif row.get('detected_images_count') == 0:
                        row['notification_state'] = 'not_required'
                except Exception:
                    pass  # Unknown is preferable to a false success or leaking SMTP diagnostics.
        result["page"] = page
        return result

    @app.get("/api/statistics/export")
    def export(result=Depends(query)):
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["地点（カメラID）", "イベントID", "日時（JST）", "動物あり", "動物種", "種名確認済み", "分類元", "AI推定種", "対策グループ", "グループルール版", "分類詳細（科・種・階級・信頼度・補正前後）", "テストデータ", "通常集計に含める", "メモ"])
        for row in result["events"]:
            writer.writerow([csv_cell(row[key]) for key in ("camera_id", "event_id", "time", "animal")] +
                            [csv_cell(" / ".join(row["species"])), row["reviewed"], row["species_source"],
                             csv_cell(" / ".join(row["ai_species"])), csv_cell(" / ".join(row["groups"])), row["group_rule_version"],
                             csv_cell(json.dumps(row["speciesnet"], ensure_ascii=False)), row["is_test"], row["include_in_statistics"], csv_cell(row["note"])])
        return Response("\ufeff" + output.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="wildlife-observations.csv"'})

    @app.get("/api/observations/{camera}/{event}/history")
    def review_history(camera: str, event: str, principal=Depends(verify_admin)):
        path = store.annotation_path(camera, event)
        if not path.exists():
            return {'history': [], 'original_inference': {}}
        data = json.loads(path.read_text(encoding='utf-8'))
        return {'history': data.get('history', []), 'original_inference': data.get('original_inference', {})}

    @app.put("/api/observations/{camera}/{event}")
    def annotate(camera: str, event: str, value: Annotation, principal=Depends(verify_admin)):
        store.save(camera, event, value, principal.get("username", ""))
        return {"status": "ok"}

    return store
