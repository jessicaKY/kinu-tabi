"""One explicit Vertex segmentation call; no image generation or retry.

Returns unreviewed, source-bound masks. Geometry checks are not semantic proof.
Callers must authorize the extra external request and review real mask quality
before enabling this provider in the member workflow.
"""
import base64
import binascii
from dataclasses import dataclass
import json

from PIL import Image, ImageChops, ImageFilter
from app.edit_regions import decode, png, sha
from app.virtual_try_on import TryOnConfig, TryOnError, application_default_token, post_prediction

LABELS = {'person', 'obi', 'protected'}
MAX_TEXT = 100_000


def invalid(message='無法確認人物與腰帶區域，未送出圖片生成。'):
    raise TryOnError('EDIT_SEGMENT_INVALID', message)


def area(mask):
    return mask.histogram()[255]


@dataclass(frozen=True)
class Segmentation:
    source_sha256: str
    person: bytes
    obi: bytes
    protected: bytes

    def editable(self, source, kind):
        if sha(source) != self.source_sha256:
            invalid('區域與目前圖片不符，未送出圖片生成。')
        original = decode(source)
        person, obi, protected = (decode(v, 'L') for v in (self.person, self.obi, self.protected))
        if any(m.size != original.size for m in (person, obi, protected)):
            invalid()
        if kind == 'SCENE':
            return ImageChops.invert(person.filter(ImageFilter.MaxFilter(5)))
        if kind == 'BELT':
            return ImageChops.subtract(obi, protected.filter(ImageFilter.MaxFilter(5)))
        invalid()


def parse_masks(source, result):
    original = decode(source)
    try:
        candidates = result['candidates']
        if len(candidates) != 1 or candidates[0].get('finishReason') != 'STOP':
            invalid()
        parts = candidates[0]['content']['parts']
        if len(parts) != 1 or not isinstance(parts[0].get('text'), str):
            invalid()
        raw = parts[0]['text']
        if len(raw) > MAX_TEXT:
            invalid()
        rows = json.loads(raw)
        if not isinstance(rows, list) or len(rows) != 3:
            invalid()
        masks = {}
        for row in rows:
            label = row['label']
            if label not in LABELS or label in masks:
                invalid()
            box = row['box_2d']
            if not isinstance(box, list) or len(box) != 4 or any(type(v) is not int for v in box):
                invalid()
            y0, x0, y1, x1 = box
            if not (0 <= y0 < y1 <= 1000 and 0 <= x0 < x1 <= 1000):
                invalid()
            encoded = row['mask']
            if not isinstance(encoded, str) or len(encoded) > 30000:
                invalid()
            if encoded.startswith('data:image/png;base64,'):
                encoded = encoded.split(',', 1)[1]
            content = base64.b64decode(encoded, validate=True)
            if not content.startswith(b'\x89PNG\r\n\x1a\n'):
                invalid()
            probability = decode(content, 'L')
            if max(probability.size) > 1024 or min(probability.size) < 4:
                invalid()
            bounds = (round(x0 * original.width / 1000), round(y0 * original.height / 1000),
                      round(x1 * original.width / 1000), round(y1 * original.height / 1000))
            width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
            if min(width, height) < 2:
                invalid()
            mask = Image.new('L', original.size)
            mask.paste(probability.resize((width, height), Image.Resampling.BILINEAR).point(
                lambda p: 255 if p >= 128 else 0), bounds[:2])
            masks[label] = mask
        person, obi, protected = (masks[k] for k in ('person', 'obi', 'protected'))
        pixels = original.width * original.height
        if not (.05 <= area(person) / pixels <= .9 and .001 <= area(obi) / pixels <= .15
                and .001 <= area(protected) / pixels <= .35):
            invalid()
        # Belt and protected anatomy must belong to the detected person.
        for mask in (obi, protected):
            if area(ImageChops.subtract(mask, person)) > area(mask) * .02:
                invalid()
        # A belt mask cannot mostly consist of hands, face or shoes.
        belt = ImageChops.subtract(obi, protected.filter(ImageFilter.MaxFilter(5)))
        if area(belt) < .6 * area(obi):
            invalid()
        return Segmentation(sha(source), png(person), png(obi), png(protected))
    except (KeyError, TypeError, ValueError, binascii.Error):
        invalid()


class Segmenter:
    def __init__(self, config: TryOnConfig, *, token_provider=application_default_token, transport=post_prediction):
        if config.model != 'gemini-2.5-flash':
            raise TryOnError('CONFIGURATION', '區域辨識模型尚未完成相容性驗證。')
        self.config, self.token_provider, self.transport = config, token_provider, transport

    def segment(self, source):
        image = decode(source)
        image.thumbnail((768, 768))
        prompt = ('Give the segmentation masks for these three regions in the image: '
                  'person: the complete single person including all hair, clothing, hands and footwear; '
                  'obi: only the visible obi belt around the waist, excluding hands, sleeves and kimono; '
                  'protected: the union of face, hair, visible skin, hands, feet and footwear. '
                  'Output a JSON list of exactly three entries. Each entry contains box_2d '
                  '[ymin,xmin,ymax,xmax] normalized to 0..1000, mask as a base64 PNG probability '
                  'map inside that box, and label exactly person, obi or protected. '
                  'Do not invent an absent region. No explanation or markdown.')
        result = self.transport(self.config.endpoint.replace(':predict', ':generateContent'),
            self.token_provider(), {'contents': [{'role': 'user', 'parts': [{'text': prompt},
                {'inlineData': {'mimeType': 'image/png', 'data': base64.b64encode(png(image)).decode()}}]}],
                'generationConfig': {'candidateCount': 1, 'temperature': 0, 'maxOutputTokens': 8192,
                                     'responseMimeType': 'application/json',
                                     'thinkingConfig': {'thinkingBudget': 0}}})
        return parse_masks(source, result)
