"""Private paths and account erasure, also usable when AI is disabled."""
import os
from pathlib import Path
from fastapi import HTTPException
from sqlalchemy import text


def directory():
    return Path(os.environ.get('TRY_ON_DIRECTORY', '/app/data/try-on-private'))


def stored_path(identifier, kind):
    if len(identifier) != 32 or any(c not in '0123456789abcdef' for c in identifier):
        raise HTTPException(404, '查無圖片。')
    if kind not in ('upload', 'photo', 'result'):
        raise ValueError('Invalid internal image kind')
    root = directory() / 'media'
    root.mkdir(parents=True, exist_ok=True)
    root.chmod(0o700)
    return root / (identifier + '.' + kind)


def erase_member(conn, uid):
    if not conn.execute(text("SELECT to_regclass('ai_try_on.sessions')")).scalar():
        return
    for table, kinds in [('photos', ('upload', 'photo')), ('jobs', ('result',))]:
        identifiers = conn.execute(text(f'SELECT id FROM ai_try_on.{table} WHERE owner_uid=:uid'), {'uid': uid}).scalars().all()
        for identifier in identifiers:
            for kind in kinds:
                stored_path(identifier, kind).unlink(missing_ok=True)
    if conn.execute(text("SELECT to_regclass('ai_try_on.mcp_tokens')")).scalar():
        for table in ('mcp_tokens','mcp_daily_usage'):
            conn.execute(text(f'DELETE FROM ai_try_on.{table} WHERE owner_uid=:uid'), {'uid': uid})
    for table in ('jobs', 'photos', 'sessions', 'daily_usage'):
        conn.execute(text(f'DELETE FROM ai_try_on.{table} WHERE owner_uid=:uid'), {'uid': uid})
