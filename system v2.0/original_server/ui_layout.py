"""Shared presentation assets for server-rendered pages."""
from pathlib import Path
from fastapi import HTTPException
from fastapi.responses import FileResponse


def layout(document, page, admin=False):
    document = document.replace('<body>', f'<body class="app-page" data-page="{page}" data-admin="{str(admin).lower()}">', 1)
    return document.replace('</head>', '<link rel="stylesheet" href="/ui-assets/common.css">'
                            '<script src="/ui-assets/common.js" defer></script></head>', 1)


def install_ui_routes(app):
    @app.get('/ui-assets/{filename}')
    def asset(filename: str):
        if filename not in ('common.css', 'common.js', 'camera_registration.js', 'camera_purge.js'):
            raise HTTPException(404)
        return FileResponse(Path(__file__).parent / 'ui' / filename)
