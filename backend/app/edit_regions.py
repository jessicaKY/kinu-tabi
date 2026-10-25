"""Fail-closed, source-bound edit regions and lossless protected compositing.

Region files are trusted operator input, never member-supplied coordinates.
There is deliberately no guessed rectangle or automatic full-image fallback.
"""
from dataclasses import dataclass
from io import BytesIO
import hashlib
import json
import math
import os
from pathlib import Path
import warnings

from PIL import Image, ImageChops, ImageStat
from app.virtual_try_on import TryOnError, MAX_IMAGE_BYTES


def sha(content):
    return hashlib.sha256(content).hexdigest()


def reject(code, message):
    raise TryOnError(code, message)


def decode(content, mode='RGB'):
    try:
        if not isinstance(content, bytes) or not 0 < len(content) <= MAX_IMAGE_BYTES:
            raise ValueError()
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(BytesIO(content)) as image:
                if image.format not in ('PNG', 'JPEG') or getattr(image, 'n_frames', 1) != 1:
                    raise ValueError()
                if image.width * image.height > 20_000_000 or min(image.size) < 1:
                    raise ValueError()
                image.load()
                return image.convert(mode)
    except (ValueError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        reject('EDIT_IMAGE_INVALID', '圖片無法安全解碼，未接受編輯結果。')


def png(image):
    output = BytesIO()
    image.save(output, format='PNG')
    value = output.getvalue()
    if len(value) > MAX_IMAGE_BYTES:
        reject('EDIT_IMAGE_INVALID', '編輯圖片超過大小限制。')
    return value


@dataclass(frozen=True)
class Region:
    source_sha256: str
    reference_sha256: str
    kind: str
    editable: bytes
    protected: bytes
    reviewed: bool
    description: str
    target_rgb: tuple | None = None

    def masks(self, source, reference, kind):
        if self.reviewed is not True or self.kind != kind or self.source_sha256 != sha(source) or self.reference_sha256 != sha(reference):
            reject('EDIT_REGION_STALE', '編輯區域尚未確認或與目前圖片不符，未送出生成。')
        original = decode(source)
        decode(reference)  # Reject corrupt references before authentication.
        editable, protected = decode(self.editable, 'L'), decode(self.protected, 'L')
        if editable.size != original.size or protected.size != original.size:
            reject('EDIT_REGION_INVALID', '編輯區域尺寸不符，未送出生成。')
        for mask in (editable, protected):
            if any(mask.histogram()[1:255]) or mask.getbbox() is None:
                reject('EDIT_REGION_INVALID', '需要已確認的黑白編輯與人物保護區域。')
        if ImageChops.multiply(editable, protected).getbbox():
            reject('EDIT_REGION_INVALID', '編輯區域與人物保護區域重疊，未送出生成。')
        coverage = editable.histogram()[255] / (original.width * original.height)
        if coverage > (0.35 if kind == 'BELT' else 0.95):
            reject('EDIT_REGION_INVALID', '編輯範圍過大，請重新確認區域。')
        if not isinstance(self.description, str) or not self.description.strip() or len(self.description) > 500:
            reject('EDIT_REGION_INVALID', '缺少已確認的編輯素材說明。')
        if kind == 'BELT' and (not isinstance(self.target_rgb, (tuple, list)) or len(self.target_rgb) != 3 or
                any(type(v) is not int or not 0 <= v <= 255 for v in self.target_rgb)):
            reject('EDIT_REGION_INVALID', '缺少已確認的腰帶顏色檢查基準。')
        return original, editable


def load_region(source, reference, kind):
    """Absent configuration blocks before authentication or generation.

The manifest and PNG masks live outside public assets. Hashes refer to exact
provider input bytes (including reference normalization), not catalog originals.
"""
    directory = os.environ.get('IMAGE_EDIT_REGION_DIRECTORY')
    if not directory:
        reject('EDIT_REGION_REQUIRED', '尚未備妥已確認的局部編輯區域，未送出生成。')
    root = Path(directory).resolve()
    key = sha(source) + '-' + sha(reference) + '-' + kind
    try:
        data = json.loads((root / (key + '.json')).read_text())
        def mask(name):
            path = (root / data[name]).resolve()
            if path.parent != root or not path.is_file() or path.stat().st_size > MAX_IMAGE_BYTES:
                raise ValueError()
            content = path.read_bytes()
            if sha(content) != data[name + 'Sha256']:
                raise ValueError()
            return content
        return Region(data['sourceSha256'], data['referenceSha256'], data['kind'],
                      mask('editable'), mask('protected'), data['reviewed'],
                      data['description'], data.get('targetRgb'))
    except (OSError, ValueError, TypeError, KeyError):
        reject('EDIT_REGION_REQUIRED', '找不到與本次圖片相符的已確認編輯區域，未送出生成。')


RATIOS = ((1, 1), (2, 3), (3, 2), (3, 4), (4, 3), (4, 5), (5, 4), (9, 16), (16, 9), (21, 9))


def prepare_canvas(original, editable):
    """Pad, never crop or stretch the member. Keep integer pixel coordinates."""
    a, b = min(RATIOS, key=lambda r: abs(math.log((original.width / original.height) / (r[0] / r[1]))))
    unit = math.ceil(max(original.width / a, original.height / b))
    size = (a * unit, b * unit)
    offset = ((size[0] - original.width) // 2, (size[1] - original.height) // 2)
    canvas = Image.new('RGB', size, 'white')
    canvas.paste(original, offset)
    mask = Image.new('L', size, 0)
    mask.paste(editable, offset)
    return canvas, mask, offset, f'{a}:{b}'


def accept_candidate(source, candidate, editable, canvas_size, offset, kind, target_rgb):
    """Basic geometry/no-op/color gate; not proof of correct pattern or anatomy."""
    image = decode(candidate)
    ratio_error = abs((image.width / image.height) / (canvas_size[0] / canvas_size[1]) - 1)
    if ratio_error > 0.01:
        reject('EDIT_QUALITY_RATIO', '編輯結果比例改變，已拒收並保留原圖；不會自動重送。')
    # Scaling happens only to the generated candidate. Source pixels are untouched.
    image = image.resize(canvas_size, Image.Resampling.LANCZOS)
    image = image.crop((offset[0], offset[1], offset[0] + source.width, offset[1] + source.height))
    difference = ImageChops.difference(source, image)
    if sum(ImageStat.Stat(difference, editable).mean) / 3 < 2:
        reject('EDIT_QUALITY_UNCHANGED', '指定區域沒有明顯變更，已拒收結果；不會自動重送。')
    if kind == 'BELT':
        # Operator-reviewed reference color; only a coarse wrong-color screen.
        matches = editable.copy()
        for channel, target in zip(image.split(), target_rgb):
            matches = ImageChops.multiply(matches, channel.point([255 if abs(v-target) <= 50 else 0 for v in range(256)]))
        if matches.histogram()[255] / editable.histogram()[255] < 0.15:
            reject('EDIT_QUALITY_COLOR', '腰帶顏色未符合參考基準，已拒收結果；不會自動重送。')
    # Hard boundary: even if the provider redraws the face, none of those pixels
    # enter the result. Binary masks intentionally avoid leaking feathered edits.
    result = source.copy()
    result.paste(image, (0, 0), editable)
    return png(result)
