"""Google VTO provider boundary; not a public upload API or a quota service.

Only call from an authorized job after consent, image validation and quota
reservation. No logging, automatic retries, storage writes or DB mutations.
"""
import base64
import binascii
from dataclasses import dataclass
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

MAX_IMAGE_BYTES = 7 * 1024 * 1024
MAX_RESPONSE_BYTES = 32 * 1024 * 1024


class TryOnError(Exception):
    def __init__(self, code, message, *, outcome_unknown=False):
        super().__init__(message)
        self.code = code
        self.outcome_unknown = outcome_unknown


@dataclass(frozen=True)
class TryOnConfig:
    project: str
    location: str
    model: str = 'virtual-try-on-001'

    def __post_init__(self):
        if not re.fullmatch(r'[a-z][a-z0-9-]{4,61}[a-z0-9]', self.project):
            raise TryOnError('CONFIGURATION', '請設定有效的 Google Cloud Project ID。')
        if not re.fullmatch(r'[a-z]+-[a-z]+[0-9]', self.location):
            raise TryOnError('CONFIGURATION', '請設定此模型可用的 Google Cloud 區域。')
        if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}', self.model):
            raise TryOnError('CONFIGURATION', 'Google 試穿模型名稱無效。')

    @classmethod
    def from_environment(cls):
        return cls(os.environ.get('GOOGLE_CLOUD_PROJECT', ''),
                   os.environ.get('GOOGLE_CLOUD_LOCATION', ''),
                   os.environ.get('TRY_ON_MODEL', 'virtual-try-on-001'))

    @property
    def endpoint(self):
        return (f'https://{self.location}-aiplatform.googleapis.com/v1/projects/'
                f'{self.project}/locations/{self.location}/publishers/google/'
                f'models/{self.model}:predict')


def image_mime(content):
    # Envelope check only. Upload validation must also decode, normalize and
    # strip metadata before reaching this provider boundary.
    if not isinstance(content, bytes) or not 0 < len(content) <= MAX_IMAGE_BYTES:
        raise TryOnError('IMAGE_INVALID', '供應商輸入圖片必須介於 1 byte 與 7 MB。')
    if content.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if content.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    raise TryOnError('IMAGE_INVALID', '試穿輸入須先轉為 JPEG 或 PNG 圖片。')


def application_default_token():
    """Resolve server-side ADC; credentials never go to the browser."""
    try:
        import google.auth
        from google.auth.transport.requests import Request as AuthRequest
    except ImportError:
        raise TryOnError('AUTH_CONFIGURATION', '尚未安裝 Google 後端認證套件。') from None
    try:
        credentials, _ = google.auth.default(scopes=['https://www.googleapis.com/auth/cloud-platform'])
        credentials.refresh(AuthRequest())
        token = credentials.token
        if not token:
            raise ValueError()
        return token
    except Exception:
        raise TryOnError('AUTH_CONFIGURATION', 'Google Cloud 後端認證失敗，請檢查 ADC 與權限。') from None


def post_prediction(endpoint, token, payload):
    req = Request(endpoint, data=json.dumps(payload).encode(), method='POST',
                  headers={'Authorization': 'Bearer ' + token,
                           'Content-Type': 'application/json'})
    try:
        with urlopen(req, timeout=120) as result:
            body = result.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            raise TryOnError('RESPONSE_INVALID', '試穿服務回應超過大小限制。', outcome_unknown=True)
        return json.loads(body)
    except HTTPError as exc:
        # Do not expose the upstream body: it can contain input or account data.
        if exc.code in (401, 403):
            raise TryOnError('PROVIDER_ACCESS', 'Google 試穿服務未授權，請檢查 API、計費與權限。') from None
        if exc.code == 429:
            raise TryOnError('PROVIDER_LIMIT', 'Google 試穿服務額度不足或忙碌。') from None
        raise TryOnError('PROVIDER_ERROR', 'Google 試穿服務未成功回應。',
                         outcome_unknown=exc.code >= 500) from None
    except (URLError, TimeoutError, OSError):
        raise TryOnError('OUTCOME_UNKNOWN', '試穿連線中斷，結果待確認，請勿自動重送。',
                         outcome_unknown=True) from None
    except (ValueError, UnicodeError):
        raise TryOnError('RESPONSE_INVALID', '試穿服務回應格式不正確。', outcome_unknown=True) from None


@dataclass(frozen=True, repr=False)
class GeneratedImage:
    content: bytes
    mime_type: str


class VirtualTryOn:
    def __init__(self, config, *, token_provider=application_default_token,
                 transport=post_prediction):
        self.config = config
        self.token_provider = token_provider
        self.transport = transport

    def generate(self, person_image, product_image):
        image_mime(person_image)
        image_mime(product_image)
        payload = {'instances': [{
            'personImage': {'image': {'bytesBase64Encoded': base64.b64encode(person_image).decode()}},
            'productImages': [{'image': {'bytesBase64Encoded': base64.b64encode(product_image).decode()}}],
        }], 'parameters': {'sampleCount': 1}}
        result = self.transport(self.config.endpoint, self.token_provider(), payload)
        if not isinstance(result, dict) or not isinstance(result.get('predictions'), list):
            raise TryOnError('RESPONSE_INVALID', '試穿服務未回傳圖片清單。', outcome_unknown=True)
        predictions = result['predictions']
        if not predictions:
            raise TryOnError('NO_IMAGE', '本次試穿沒有產生可用圖片。')
        if len(predictions) != 1 or not isinstance(predictions[0], dict):
            raise TryOnError('RESPONSE_INVALID', '試穿服務回傳圖片數量或格式異常。', outcome_unknown=True)
        prediction = predictions[0]
        encoded = prediction.get('bytesBase64Encoded')
        if not isinstance(encoded, str) or len(encoded) > ((MAX_IMAGE_BYTES + 2) // 3) * 4:
            raise TryOnError('NO_IMAGE', '試穿服務未提供可用的內嵌圖片。', outcome_unknown=True)
        try:
            content = base64.b64decode(encoded, validate=True)
            mime = image_mime(content)
        except (binascii.Error, ValueError, TryOnError):
            raise TryOnError('RESPONSE_INVALID', '試穿結果不是有效的 JPEG／PNG 圖片資料。',
                             outcome_unknown=True) from None
        if prediction.get('mimeType') != mime:
            raise TryOnError('RESPONSE_INVALID', '試穿結果的圖片格式不一致。', outcome_unknown=True)
        return GeneratedImage(content, mime)
