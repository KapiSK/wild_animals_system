"""SpeciesNet crop classification on original images, using existing MD boxes.

The runtime is optional and imported lazily. Geographic postprocessing uses
official model rules; suggestions are never human-confirmed observations.
"""
import logging
import math
import os
import threading
import time
from datetime import datetime, timezone

DEFAULT_MODEL = "kaggle:google/speciesnet/pyTorch/v4.0.3a/1"
JAPANESE_NAMES = {
    "cervus nippon": "ニホンジカ", "sus scrofa": "イノシシ",
    "ursus thibetanus": "ツキノワグマ", "ursus arctos": "ヒグマ",
    "vulpes vulpes": "キツネ", "paguma larvata": "ハクビシン",
    "procyon lotor": "アライグマ", "macaca fuscata": "ニホンザル",
    "capricornis crispus": "ニホンカモシカ", "lepus brachyurus": "ニホンノウサギ",
    "meles anakuma": "ニホンアナグマ", "martes melampus": "テン",
}


def candidate(label, score):
    """SpeciesNet label: UUID;class;order;family;genus;species;common name."""
    parts = str(label).split(";")
    score = float(score)
    if len(parts) != 7 or not math.isfinite(score) or not 0 <= score <= 1:
        raise ValueError("Invalid SpeciesNet classification")
    scientific = " ".join(parts[4:6]).strip() if parts[4] and parts[5] else ""
    return {"label": label, "scientific_name": scientific,
            "name": JAPANESE_NAMES.get(scientific.lower(), parts[6] or scientific or "不明"),
            "score": score, "is_species": bool(scientific) and scientific.lower() != "homo sapiens"}


def accepted_species(metadata):
    """One event can contain several species; repeated frames count only once."""
    names = set()
    for result in (metadata.get("speciesnet") or {}).values():
        if result.get("status") != "ok":
            continue
        for detection in result.get("detections", []):
            if detection.get("accepted") and detection.get("candidates"):
                names.add(detection["candidates"][0]["name"])
    return sorted(names)


class SpeciesClassifier:
    def __init__(self, enabled=True, model_name=DEFAULT_MODEL, device=None,
                 threshold=0.8, runner=None, country="", geofencer=None):
        if not math.isfinite(threshold) or not 0 <= threshold <= 1:
            raise ValueError("SPECIESNET_MIN_CONF must be between 0 and 1")
        self.enabled, self.model_name, self.device = enabled, model_name, device
        self.threshold = threshold
        if country not in ("", "JPN"):
            raise ValueError("SPECIESNET_COUNTRY must be empty or JPN")
        self.country = country
        self.geofencer = geofencer or self._geofence
        self.ensemble = None
        self.runner = runner or self._predict
        self.model = None
        self.lock = threading.Lock()
        self.retry_after = 0

    @classmethod
    def from_env(cls):
        return cls(enabled=os.getenv("SPECIESNET_ENABLED", "true").lower() in ("1", "true", "yes"),
                   model_name=os.getenv("SPECIESNET_MODEL", DEFAULT_MODEL),
                   device=os.getenv("SPECIESNET_DEVICE") or "cpu",
                   threshold=float(os.getenv("SPECIESNET_MIN_CONF", "0.8")),
                   country=os.getenv("SPECIESNET_COUNTRY", "").strip().upper())

    def _geofence(self, candidates):
        from speciesnet.ensemble import SpeciesNetEnsemble
        from speciesnet.geofence_utils import geofence_animal_classification
        if self.ensemble is None:
            self.ensemble = SpeciesNetEnsemble(self.model_name, geofence=True)
        label, score, source = geofence_animal_classification(
            labels=[c['label'] for c in candidates], scores=[c['score'] for c in candidates],
            country=self.country, admin1_region=None,
            taxonomy_map=self.ensemble.taxonomy_map, geofence_map=self.ensemble.geofence_map,
            enable_geofence=True)
        return candidate(label, score), source

    def _predict(self, image_path, boxes):
        from PIL import Image, ImageOps
        from speciesnet.classifier import SpeciesNetClassifier
        from speciesnet.utils import BBox
        if self.model is None:
            model = SpeciesNetClassifier(self.model_name, device=self.device)
            if model.model_info.type_ != "always_crop":
                raise ValueError("Use the SpeciesNet always_crop model (v4.0.3a)")
            self.model = model
        results = []
        with Image.open(image_path) as image:
            # YOLOv5 AutoShape also applies EXIF orientation before detection.
            image = ImageOps.exif_transpose(image).convert("RGB")
            for offset in range(0, len(boxes), 8):
                batch = boxes[offset:offset + 8]
                if any(int(b[2] * image.width) < 1 or int(b[3] * image.height) < 1 for b in batch):
                    raise ValueError("Empty animal crop")
                crops = self.model.preprocess(image, bboxes=[BBox(*box) for box in batch])
                prediction = self.model.predict(str(image_path), crops, num_classes=3)
                if prediction.get("failures"):
                    raise RuntimeError("SpeciesNet classifier failure")
                results.extend(prediction["classifications_list"])
        return results

    def classify(self, image_path, detections):
        result = {"schema_version": 2, "candidate_limit": 3,
                  "model": self.model_name, "threshold": self.threshold,
                  "geofencing": bool(self.country), "country": self.country,
                  "classified_at": datetime.now(timezone.utc).isoformat(),
                  "detections": []}
        if not self.enabled:
            return dict(result, status="disabled")
        # original_server stores YOLO's zero-based IDs: animal=0, person=1.
        animals = [(i, d) for i, d in enumerate(detections)
                   if str(d.get("label", "")).lower() == "animal" or
                   (not d.get("label") and str(d.get("category")) == "0")]
        if not animals:
            return dict(result, status="no_animals")
        started = time.perf_counter()
        with self.lock:
            if time.monotonic() < self.retry_after:
                return dict(result, status="error", error="retry_cooldown")
            try:
                boxes = []
                for _, detection in animals:
                    x, y, w, h = map(float, detection["bbox"])
                    if not all(math.isfinite(v) for v in (x, y, w, h)) or w <= 0 or h <= 0:
                        raise ValueError("Invalid detection box")
                    right, bottom = min(1.0, x + w), min(1.0, y + h)
                    x, y = max(0.0, x), max(0.0, y)
                    if right <= x or bottom <= y:
                        raise ValueError("Detection outside image")
                    boxes.append([x, y, right-x, bottom-y])
                predictions = self.runner(image_path, boxes)
                if len(predictions) != len(boxes):
                    raise ValueError("SpeciesNet crop count mismatch")
                for (index, detection), box, prediction in zip(animals, boxes, predictions):
                    labels, scores = prediction["classes"], prediction["scores"]
                    if not labels or len(labels) != len(scores):
                        raise ValueError("Missing classification scores")
                    candidates = sorted([candidate(label, score) for label, score in zip(labels, scores)],
                                        key=lambda c: c["score"], reverse=True)[:3]
                    top = candidates[0]
                    raw_candidates = candidates
                    source = 'classifier'
                    if self.country:
                        top, source = self.geofencer(candidates)
                        # Raw alternatives remain auditable, but are never promoted
                        # to a species when the top prediction rolls up to a family.
                        candidates = [top]
                    result["detections"].append({"detection_index": index, "bbox": box,
                                                 "detector_label": detection.get('label'),
                                                 "detector_category": detection.get('category'),
                                                 "detector_confidence": detection.get('conf', detection.get('confidence')),
                                                 "candidates": candidates,
                                                 "raw_candidates": raw_candidates,
                                                 "prediction_source": source,
                                                 "accepted": top["is_species"] and top["score"] >= self.threshold})
                result["status"] = "ok"
            except Exception as exc:
                # Species inference must not prevent detection, persistence, or alerts.
                logging.getLogger(__name__).exception("SpeciesNet classification failed")
                self.retry_after = time.monotonic() + 60
                result.update(status="error", error=type(exc).__name__, detections=[])
        result["elapsed_ms"] = round((time.perf_counter()-started)*1000, 2)
        from original_server.taxonomy_groups import enrich_result
        return enrich_result(result)
