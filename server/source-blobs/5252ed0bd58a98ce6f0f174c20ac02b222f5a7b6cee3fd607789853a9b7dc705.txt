"""Single-call Vertex Gemini image editing. No retries or implicit generation."""
import base64
import binascii
import os
from app.virtual_try_on import (TryOnConfig, TryOnError, GeneratedImage, image_mime,
    application_default_token, post_prediction, MAX_IMAGE_BYTES)


class ImageEditor:
    def __init__(self, config=None, *, token_provider=application_default_token, transport=post_prediction):
        self.config = config or TryOnConfig(os.environ.get('GOOGLE_CLOUD_PROJECT', ''),
            os.environ.get('IMAGE_EDIT_LOCATION', os.environ.get('GOOGLE_CLOUD_LOCATION', '')),
            os.environ.get('IMAGE_EDIT_MODEL', 'gemini-2.5-flash-image'))
        self.token_provider, self.transport = token_provider, transport

    def edit(self, source, reference, kind):
        if kind not in ('BELT', 'SCENE'):
            raise TryOnError('EDIT_KIND', '不支援的圖片編輯。')
        instruction = ('Replace only the obi belt on the person in image 1 with the obi in image 2. '
            'Match its color, pattern and material; do not copy any kimono or person from image 2.'
            if kind == 'BELT' else
            'Replace only the background of image 1 using the location shown in image 2. '
            'Do not copy people from image 2. Keep the complete person from image 1.')
        prompt = instruction + (' Preserve the exact face, identity, hair, body, pose, hands, '
            'kimono, footwear, framing and all other details of image 1. Return exactly one edited image.')
        parts = [{'text': prompt}] + [{'inlineData': {'mimeType': image_mime(value),
            'data': base64.b64encode(value).decode()}} for value in (source, reference)]
        result = self.transport(self.config.endpoint.replace(':predict', ':generateContent'),
            self.token_provider(), {'contents': [{'role': 'user', 'parts': parts}],
                'generationConfig': {'candidateCount': 1, 'responseModalities': ['TEXT', 'IMAGE']}})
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
            return GeneratedImage(image, mime)
        except (KeyError, TypeError, ValueError, binascii.Error, TryOnError):
            raise TryOnError('EDIT_RESPONSE_INVALID', '圖片編輯未回傳一張有效圖片，請先查核結果；不會自動重送。', outcome_unknown=True) from None
