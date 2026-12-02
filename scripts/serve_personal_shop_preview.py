"""Loopback-only personal-shop preview with separate persistent local data.

Does not load .env, seed merchant data, or start external-table listeners.
Model APIs are only called after explicit requests with user-configured credentials.
Use the normal Plan deployment to use its existing credentials and workers.
"""
from __future__ import annotations

import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
os.environ.update(ALLOW_LOCAL_NO_AUTH='true', APP_SESSION_SECRET='', APP_LOGIN_PASSWORD_HASH='', ADMIN_TOKEN='')
os.environ['PLAN_DATA_DIR'] = str(ROOT / 'test_outputs' / 'personal-shop-local' / 'data')
os.environ['PLAN_STORAGE_DIR'] = str(ROOT / 'test_outputs' / 'personal-shop-local' / 'storage')

from app.database import init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.manual_jobs import start_manual_workers  # noqa: E402


@asynccontextmanager
async def preview_lifespan(_):
    init_db()
    start_manual_workers()
    yield


if __name__ == '__main__':
    import uvicorn

    app.router.lifespan_context = preview_lifespan
    print('Personal shop local preview: 127.0.0.1:18100; independent data; no background listeners.')
    uvicorn.run(app, host='127.0.0.1', port=18100)
