import base64
from io import BytesIO
import json
import unittest
from PIL import Image, ImageChops
from app.edit_regions import png
from app.edit_segmentation import Segmenter, parse_masks, area
from app.virtual_try_on import TryOnConfig, TryOnError


def source():
    return png(Image.new('RGB', (200, 300), 'white'))


def row(label, box):
    return {'label': label, 'box_2d': box,
            'mask': base64.b64encode(png(Image.new('L', (32, 32), 255))).decode()}


def response():
    rows = [row('person', [50, 250, 950, 750]), row('obi', [400, 300, 500, 700]),
            row('protected', [50, 350, 200, 650])]
    return {'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': json.dumps(rows)}]}}]}


class SegmentationTests(unittest.TestCase):
    def assert_bad(self, r):
        with self.assertRaises(TryOnError):
            parse_masks(source(), r)

    def change(self, fn):
        r = response(); rows = json.loads(r['candidates'][0]['content']['parts'][0]['text'])
        fn(rows);r['candidates'][0]['content']['parts'][0]['text'] = json.dumps(rows);return r

    def test_source_bound_and_protected(self):
        s = parse_masks(source(), response())
        belt = s.editable(source(), 'BELT'); background = s.editable(source(), 'SCENE')
        person = Image.open(BytesIO(s.person))
        self.assertEqual(area(ImageChops.multiply(background, person)), 0)
        self.assertGreater(area(belt), 0)
        with self.assertRaises(TryOnError):
            s.editable(png(Image.new('RGB',(200,300),'red')), 'BELT')

    def test_duplicate_rejected(self): self.assert_bad(self.change(lambda r:r[1].update(label='person')))
    def test_no_full_image_belt(self): self.assert_bad(self.change(lambda r:r[1].update(box_2d=[0,0,1000,1000])))
    def test_outside_person_rejected(self): self.assert_bad(self.change(lambda r:r[1].update(box_2d=[300,0,400,200])))
    def test_corrupt_mask_rejected(self): self.assert_bad(self.change(lambda r:r[1].update(mask='AAAA')))
    def test_bad_box_rejected(self): self.assert_bad(self.change(lambda r:r[1].update(box_2d=[0,0,1001,1000])))
    def test_boolean_box_rejected(self): self.assert_bad(self.change(lambda r:r[1].update(box_2d=[True,0,50,50])))
    def test_truncation_rejected(self):
        r=response();r['candidates'][0]['finishReason']='MAX_TOKENS';self.assert_bad(r)
    def test_text_only_schema(self): self.assert_bad({'candidates': []})
    def test_invalid_source_before_token(self):
        def unexpected(*args): self.fail('Authentication or provider must not run')
        s=Segmenter(TryOnConfig('fixture-project','us-central1','gemini-2.5-flash'),token_provider=unexpected,transport=unexpected)
        with self.assertRaises(TryOnError):s.segment(b'bad')
    def test_one_call_and_bounded_tokens(self):
        calls=[]
        def transport(url,token,payload): calls.append(payload);return response()
        s=Segmenter(TryOnConfig('fixture-project','us-central1','gemini-2.5-flash'),token_provider=lambda:'fixture',transport=transport)
        s.segment(source());self.assertEqual(len(calls),1)
        self.assertEqual(calls[0]['generationConfig']['maxOutputTokens'],8192)
        self.assertEqual(calls[0]['generationConfig']['thinkingConfig']['thinkingBudget'],0)
    def test_failure_not_retried(self):
        calls=[]
        def transport(*args):calls.append(1);raise TryOnError('OUTCOME_UNKNOWN','fixture',outcome_unknown=True)
        s=Segmenter(TryOnConfig('fixture-project','us-central1','gemini-2.5-flash'),token_provider=lambda:'fixture',transport=transport)
        with self.assertRaises(TryOnError):s.segment(source())
        self.assertEqual(len(calls),1)


if __name__ == '__main__': unittest.main()
