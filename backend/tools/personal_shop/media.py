"""Local original-media storage. No external upload or Live conversion."""
from __future__ import annotations

import uuid
from pathlib import Path

from app import database as db

MAX_BYTES = 40 * 1024 * 1024
TYPES = {
    '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png',
    '.webp': 'image/webp', '.heic': 'image/heic', '.heif': 'image/heif',
    '.mov': 'video/quicktime', '.mp4': 'video/mp4',
}


class MediaError(ValueError):
    pass


def ensure_schema(conn):
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS personal_shop_assets (
            id TEXT PRIMARY KEY, product_id TEXT NOT NULL,
            filename TEXT NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL,
            content_type TEXT NOT NULL, size_bytes INTEGER NOT NULL,
            path TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS personal_shop_assets_product ON personal_shop_assets(product_id);
        CREATE TABLE IF NOT EXISTS personal_shop_image_tasks (
            id TEXT PRIMARY KEY, product_id TEXT NOT NULL,
            source_asset_id TEXT NOT NULL, task_id TEXT NOT NULL,
            product_revision INTEGER NOT NULL, created_at TEXT NOT NULL
        );
    ''')


def public(row):
    result = dict(row)
    result.pop('path', None)
    result['url'] = f"/api/personal-shop/assets/{result['id']}/file"
    return result


def list_assets(conn, product_id):
    return [public(row) for row in conn.execute(
        'SELECT * FROM personal_shop_assets WHERE product_id=? ORDER BY created_at,id', (product_id,))]


def check_signature(suffix, header):
    if suffix in {'.jpg', '.jpeg'}:
        return header.startswith(b'\xff\xd8\xff')
    if suffix == '.png':
        return header.startswith(b'\x89PNG\r\n\x1a\n')
    if suffix == '.webp':
        return header.startswith(b'RIFF') and header[8:12] == b'WEBP'
    if suffix in {'.heic', '.heif', '.mp4', '.mov'}:
        return len(header) >= 12 and header[4:8] in {b'ftyp', b'moov', b'mdat', b'wide'}
    return False


def save_asset(conn, product_id, upload, kind, label):
    if conn.execute('SELECT count(*) FROM personal_shop_assets WHERE product_id=?', (product_id,)).fetchone()[0] >= 50:
        raise MediaError('每款最多保存50份素材，请先整理现有文件。')
    filename = (upload.filename or '未命名').replace('\\', '/').split('/')[-1][:180]
    suffix = Path(filename).suffix.lower()
    if suffix not in TYPES:
        raise MediaError('支持 JPG、PNG、WebP、HEIC、HEIF、MOV、MP4；Live 请同时选择原始图片和视频。')
    header = upload.file.read(32)
    if not check_signature(suffix, header):
        raise MediaError('文件内容与扩展名不符，请上传原始图片或视频。')
    folder = db.UPLOAD_DIR / 'personal-shop'
    folder.mkdir(parents=True, exist_ok=True)
    asset_id = uuid.uuid4().hex
    path = folder / (asset_id + suffix)
    size = 0
    try:
        with path.open('xb') as stream:
            part = header
            while part:
                size += len(part)
                if size > MAX_BYTES:
                    raise MediaError('单个素材不能超过40MB。')
                stream.write(part)
                part = upload.file.read(1024 * 1024)
        conn.execute('INSERT INTO personal_shop_assets VALUES (?,?,?,?,?,?,?,?,?)',
                     (asset_id, product_id, filename, kind, label, TYPES[suffix], size, str(path), db.now_iso()))
        return public(conn.execute('SELECT * FROM personal_shop_assets WHERE id=?', (asset_id,)).fetchone())
    except Exception:
        path.unlink(missing_ok=True)
        raise


def asset_file(conn, asset_id):
    row = conn.execute('SELECT * FROM personal_shop_assets WHERE id=?', (asset_id,)).fetchone()
    if not row:
        raise LookupError('素材不存在')
    path = Path(row['path']).resolve()
    folder = (db.UPLOAD_DIR / 'personal-shop').resolve()
    if not path.is_relative_to(folder) or not path.is_file():
        raise LookupError('原始素材文件不存在')
    return row, path


def image_tasks(conn, product_id):
    return [dict(row) for row in conn.execute('''
        SELECT l.id,l.source_asset_id,l.task_id,l.product_revision,l.created_at,
               p.main_image_status AS status,p.error_message,
               (SELECT a.id FROM generated_assets a WHERE a.product_task_id=l.task_id
                ORDER BY a.created_at DESC,a.rowid DESC LIMIT 1) AS asset_id
        FROM personal_shop_image_tasks l JOIN product_tasks p ON p.id=l.task_id
        WHERE l.product_id=? ORDER BY l.created_at DESC,l.rowid DESC
    ''', (product_id,))]
