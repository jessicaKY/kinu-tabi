"""Single-call Vertex Gemini image editing. No retries or implicit generation."""
import base64
import binascii
import os
from app.virtual_try_on import (TryOnConfig, TryOnError, GeneratedImage, image_mime,
    application_default_token, post_prediction, MAX_IMAGE_BYTES)
from app.edit_regions import load_region, prepare_canvas, accept_candidate, png


class ImageEditor:
    def __init__(self, config=None, *, token_provider=application_default_token, transport=post_prediction,
                 region_provider=load_region):
        self.config = config or TryOnConfig(os.environ.get('GOOGLE_CLOUD_PROJECT', ''),
            os.environ.get('IMAGE_EDIT_LOCATION', os.environ.get('GOOGLE_CLOUD_LOCATION', '')),
            os.environ.get('IMAGE_EDIT_MODEL', 'gemini-2.5-flash-image'))
        self.token_provider, self.transport = token_provider, transport
        self.region_provider = region_provider

    def edit(self, source, reference, kind):
        if kind not in ('BELT', 'SCENE'):
            raise TryOnError('EDIT_KIND', '不支援的圖片編輯。')
        # Validate source-bound reviewed masks before authentication/billable work.
        region = self.region_provider(source, reference, kind)
        original, editable = region.masks(source, reference, kind)
        canvas, mask, offset, ratio = prepare_canvas(original, editable)
        instruction = ('Replace only the obi belt on the person in image 1 with the obi in image 2. '
            'Match its color, pattern and material; do not copy any kimono or person from image 2.'
            if kind == 'BELT' else
            'Replace only the background of image 1 using the location shown in image 2. '
            'Do not copy people from image 2. Keep the complete person from image 1.')
        prompt = instruction + (' Image 3 is a coordinate-aligned editing guide: white is editable, '
            'black must stay unchanged. It is not a product or a background. '
            'Preserve the full head-to-toe person, face, hair, pose, hands, kimono, footwear '
            'and framing of image 1. Do not crop, zoom, move or resize the person. '
            f'Return exactly one image with aspect ratio {ratio}. '
            'Target appearance: ' + region.description)
        parts = [{'text': prompt}] + [{'inlineData': {'mimeType': image_mime(value),
            'data': base64.b64encode(value).decode()}} for value in (png(canvas), reference, png(mask))]
        result = self.transport(self.config.endpoint.replace(':predict', ':generateContent'),
            self.token_provider(), {'contents': [{'role': 'user', 'parts': parts}],
                'generationConfig': {'candidateCount': 1, 'responseModalities': ['TEXT', 'IMAGE'],
                                     'imageConfig': {'aspectRatio': ratio}}})
        try:
            candidates = result['candidates']
            if len(candidates) != 1:
                raise ValueError()
            images = [p['inlineData'] for p in candidates[0]['content']['parts'] if 'inlineData' in p]
            if len(images) != 1:
                raise ValueError()
            value = images[0]
            if len(value['data']) > ((MAX_IMAGE_BYTES + 2) // 3) * 4:
                raise ValueError()
            image = base64.b64decode(value['data'], validate=True)
            mime = image_mime(image)
            if value['mimeType'] != mime:
                raise ValueError()
        except (KeyError, TypeError, ValueError, binascii.Error, TryOnError):
            raise TryOnError('EDIT_RESPONSE_INVALID', '圖片編輯未回傳一張有效圖片，請先查核結果；不會自動重送。', outcome_unknown=True) from None
        protected = accept_candidate(original, image, editable, canvas.size, offset, kind, region.target_rgb)
        return GeneratedImage(protected, 'image/png')
