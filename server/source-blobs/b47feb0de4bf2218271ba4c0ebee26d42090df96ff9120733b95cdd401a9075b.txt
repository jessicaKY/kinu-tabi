"""Bounded image decoding, metadata removal and private local storage."""
from io import BytesIO
import json
import hashlib
import os
from pathlib import Path
import secrets
import warnings

from fastapi import HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError
from app.try_on_storage import directory, stored_path

Image.MAX_IMAGE_PIXELS = 20_000_000


def asset_directory():
    return Path(os.environ.get('TRY_ON_ASSET_DIRECTORY', '/app/data/try-on-assets'))


def asset_catalog():
    try:
        rows = json.loads((asset_directory() / 'garments.json').read_text())
        return {row['id']: row for row in rows if row.get('enabled') is True}
    except (OSError, ValueError, TypeError, KeyError):
        return {}


def asset_path(identifier, reference=None):
    row = asset_catalog().get(identifier)
    if not row:
        raise HTTPException(422, '這款和服尚未提供試穿素材。')
    variant = next((v for v in row.get('outfitReferences', []) if v['id'] == reference), None) if reference is not None else None
    if reference is not None and not variant:
        raise HTTPException(422, '所選和服與腰帶尚未提供搭配素材。')
    path = (asset_directory() / (variant or row)['file']).resolve()
    if path.parent != asset_directory().resolve() or not path.is_file():
        raise HTTPException(503, '和服試穿素材暫時無法讀取。')
    if variant and hashlib.sha256(path.read_bytes()).hexdigest() != variant['sha256']:
        raise HTTPException(503, '搭配素材校驗失敗，暫停生成。')
    return path


def private_write(path, content):
    temporary = path.with_name(path.name + '.' + secrets.token_hex(8) + '.tmp')
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as target:
            target.write(content)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def normalize(content):
    if not 0 < len(content) <= 10 * 1024 * 1024:
        raise HTTPException(422, '照片上限為 10 MB。')
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(BytesIO(content)) as source:
                if source.format not in ('JPEG', 'PNG', 'HEIF'):
                    raise HTTPException(422,'僅支援 JPEG、PNG 或 HEIC 照片。')
                if getattr(source,'n_frames',1)!=1:
                    raise HTTPException(422,'請使用單張靜態照片，不支援動畫或多張影像。')
                if source.width < 256 or source.height < 256:
                    raise HTTPException(422,'照片寬度與高度都須至少 256px，請使用較清楚的照片。')
                source.load()
                oriented = ImageOps.exif_transpose(source).convert('RGB')
                oriented.thumbnail((2048, 2048))
                # Fresh pixels eliminate EXIF/GPS/comments and embedded metadata.
                clean = Image.new('RGB', oriented.size)
                clean.paste(oriented)
                output = BytesIO()
                clean.save(output, format='JPEG', quality=92)
                encoded=output.getvalue()
                if len(encoded)>7*1024*1024:
                    raise HTTPException(422,'照片轉換後仍過大，請換用較小的照片。')
                return encoded
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError,
            Image.DecompressionBombWarning):
        raise HTTPException(422, '照片無法解碼，請使用至少 256×256 的單張 JPEG、PNG 或 HEIC 圖片。') from None


def validate_result(content, mime):
    if not 0 < len(content) <= 7 * 1024 * 1024:
        raise ValueError('Invalid generated image size')
    with warnings.catch_warnings():
        warnings.simplefilter('error', Image.DecompressionBombWarning)
        with Image.open(BytesIO(content)) as result:
            if {'PNG': 'image/png', 'JPEG': 'image/jpeg'}.get(result.format) != mime:
                raise ValueError('Invalid generated image format')
            result.verify()
