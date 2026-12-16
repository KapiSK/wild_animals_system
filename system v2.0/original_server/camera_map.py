"""Camera locations and permission-scoped map data."""
import json
import os
from pathlib import Path
import tempfile
import threading

from fastapi import Depends, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

try:
    from .observations import Observations, summarize
except ImportError:
    from observations import Observations, summarize


class Location(BaseModel):
    model_config = ConfigDict(extra='forbid')
    display_name: str = Field(default='', max_length=80)
    latitude: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    note: str = Field(default='', max_length=500)
    marker_color: str = Field(default='#17664d', pattern=r'^#[0-9a-fA-F]{6}$')

    @model_validator(mode='after')
    def coordinate_pair(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError('緯度・経度はセットで指定してください')
        self.display_name = self.display_name.strip()
        return self


class Locations:
    def __init__(self, root):
        self.root = Path(root)
        self.lock = threading.RLock()

    def path(self, camera):
        return self.root / (Observations.valid_id(camera) + '.json')

    def read(self, camera):
        path = self.path(camera)
        return Location.model_validate_json(path.read_text(encoding='utf-8')) if path.exists() else Location()

    def save(self, camera, value):
        path = self.path(camera)
        with self.lock:
            self.root.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(prefix='.location-', dir=self.root)
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                    stream.write(value.model_dump_json(indent=2))
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(name, path)
            finally:
                Path(name).unlink(missing_ok=True)


def camera_display_names(metadata_dir, visible_ids):
    """Resolve names once per visible camera, including historical events."""
    locations = Locations(Path(metadata_dir).parent / 'camera_locations')
    names = {}
    for camera in set(visible_ids):
        try:
            name = locations.read(camera).display_name
        except (OSError, ValueError, HTTPException):
            continue
        if name:
            names[camera] = name
    return names


def install_map_routes(app, metadata_dir, available_cameras, verify_credentials,
                       verify_admin, security, get_optional_principal):
    metadata = Path(metadata_dir)
    locations = Locations(metadata.parent / 'camera_locations')
    observations = Observations(metadata, metadata.parent / 'observation_annotations')
    ui = Path(__file__).parent / 'ui'

    def known_cameras():
        return (set(available_cameras()) | {p.name for p in metadata.iterdir() if p.is_dir()}
                if metadata.exists() else set(available_cameras()))

    @app.get('/map')
    def map_page(request: Request, credentials=Depends(security)):
        if not get_optional_principal(request, credentials):
            return RedirectResponse('/login', status_code=303)
        return FileResponse(ui / 'camera_map.html', headers={'Cache-Control': 'no-store'})

    @app.get('/map-assets/{filename}')
    def map_asset(filename: str):
        if filename not in ('leaflet.js', 'leaflet.css', 'LICENSE'):
            raise HTTPException(404)
        return FileResponse(ui / 'vendor' / 'leaflet' / filename)

    @app.get('/api/camera-map')
    def map_data(principal=Depends(verify_credentials)):
        ids = known_cameras()
        if principal.get('role') != 'admin':
            ids &= set(principal.get('allowed_cameras') or [])
        rows, skipped = observations.read(principal)
        latest = {}
        for row in summarize(rows)['events']:
            latest.setdefault(row['camera_id'], row)
        cameras = []
        for camera in sorted(ids):
            try:
                value = locations.read(camera)
                location_error = False
            except (OSError, ValueError, HTTPException):
                value, location_error = Location(), True
            row = latest.get(camera)
            cameras.append({'camera_id': camera, **value.model_dump(), 'location_error': location_error,
                'latest': {key: row[key] for key in ('event_id', 'time', 'is_test', 'species', 'groups', 'species_source',
                    'classification_state', 'images', 'person', 'animal')} if row else None})
        return JSONResponse({'cameras': cameras, 'can_edit': principal.get('role') == 'admin',
                             'skipped_events': skipped}, headers={'Cache-Control': 'no-store'})

    @app.put('/api/camera-map/{camera}')
    def save_location(camera: str, value: Location, principal=Depends(verify_admin)):
        Observations.valid_id(camera)
        try:
            with locations.lock:
                if camera not in known_cameras():
                    raise HTTPException(404, 'カメラを先に登録してください')
                locations.save(camera, value)
        except OSError:
            raise HTTPException(500, '保存できません。サーバーの書き込み権限を確認してください。') from None
        return {'status': 'ok'}

    return locations
