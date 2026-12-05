"""Validated, atomic .env editing for administrator setup; no ML imports."""
import os
from pathlib import Path
import re
import tempfile
import threading
from typing import Literal

from dotenv import dotenv_values, set_key
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator


class Settings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    SENDER_EMAIL: str = ''
    RECIPIENT_EMAIL: str = ''
    SMTP_SERVER: str = 'smtp.gmail.com'
    SMTP_PORT: int = Field(default=587, ge=1, le=65535)
    SENDER_PASSWORD: str = ''
    SPECIESNET_ENABLED: bool = True
    SPECIESNET_COUNTRY: Literal['', 'JPN'] = ''
    SPECIESNET_MIN_CONF: float = Field(default=0.8, ge=0, le=1, allow_inf_nan=False)
    SPECIESNET_DEVICE: str = 'cpu'
    SPECIESNET_CPU_THREADS: int = Field(default=1, ge=1, le=8)

    @field_validator('SENDER_EMAIL', 'RECIPIENT_EMAIL', 'SMTP_SERVER', 'SENDER_PASSWORD', 'SPECIESNET_DEVICE')
    @classmethod
    def single_line(cls, value):
        if any(c in value for c in ('\r', '\n', '\x00')):
            raise ValueError('改行は使用できません')
        return value

    @field_validator('SPECIESNET_DEVICE')
    @classmethod
    def device(cls, value):
        value = value.strip() or 'cpu'
        if not re.fullmatch(r'cpu|cuda(?::[0-9]+)?', value):
            raise ValueError('cpu / cuda / cuda:0 などを指定してください')
        return value


class SettingsStore:
    def __init__(self, path, environment=None):
        self.path = Path(path)
        env = os.environ if environment is None else environment
        self.active = Settings(**{k: env[k] for k in Settings.model_fields if k in env})
        self.lock = threading.Lock()

    def saved(self):
        values = self.active.model_dump()
        if self.path.exists():
            values.update({k: v for k, v in dotenv_values(self.path, interpolate=False).items()
                           if k in values and v is not None})
        return Settings(**values)

    @staticmethod
    def public(settings):
        values = settings.model_dump(exclude={'SENDER_PASSWORD'})
        values['password_configured'] = bool(settings.SENDER_PASSWORD)
        return values

    def state(self):
        saved = self.saved()
        return {'saved': self.public(saved), 'active': self.public(self.active),
                'restart_required': saved != self.active}

    def save(self, config):
        with self.lock:
            # Empty secret means keep the saved password; never send it to the UI.
            if not config.SENDER_PASSWORD:
                config = config.model_copy(update={'SENDER_PASSWORD': self.saved().SENDER_PASSWORD})
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(prefix='.settings-', dir=self.path.parent)
            os.close(fd)
            temporary = Path(name)
            try:
                if self.path.exists():
                    temporary.write_bytes(self.path.read_bytes())
                for key, value in config.model_dump().items():
                    text = str(value).lower() if isinstance(value, bool) else str(value)
                    set_key(str(temporary), key, text, quote_mode='always')
                os.replace(temporary, self.path)
            finally:
                temporary.unlink(missing_ok=True)
            return self.state()


def install_settings_routes(app, path, verify_admin):
    store = SettingsStore(path)

    @app.get('/api/config/runtime')
    def get_settings(admin=Depends(verify_admin)):
        try:
            return store.state()
        except Exception:
            raise HTTPException(500, '設定ファイルを読み込めません。サーバーの設定を確認してください。') from None

    @app.post('/api/config/runtime')
    def save_settings(config: Settings, admin=Depends(verify_admin)):
        try:
            return store.save(config)
        except Exception:
            raise HTTPException(500, '設定を保存できません。設定ファイルの権限を確認してください。') from None

    return store
