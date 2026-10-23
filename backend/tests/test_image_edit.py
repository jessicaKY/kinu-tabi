import base64
import unittest
from unittest.mock import patch
from PIL import Image
from app.image_edit import ImageEditor
from app.edit_regions import png, decode
from app.virtual_try_on import TryOnConfig, TryOnError
from test_edit_regions import fixture

CONFIG=TryOnConfig('example-project','us-central1','gemini-2.5-flash-image')

def response(image):
    return {'candidates':[{'content':{'parts':[{'inlineData':{
        'mimeType':'image/png','data':base64.b64encode(image).decode()}}]}}]}

class ImageEditTests(unittest.TestCase):
    def test_one_call_fixed_canvas_and_guide(self):
        source, reference, region=fixture();calls=[]
        def transport(url,token,payload):
            calls.append(payload)
            self.assertTrue(url.endswith('/gemini-2.5-flash-image:generateContent'))
            self.assertEqual(payload['generationConfig']['imageConfig']['aspectRatio'],'4:5')
            parts=payload['contents'][0]['parts']
            self.assertEqual(len(parts),4)
            self.assertIn(region.description,parts[0]['text'])
            for part in [parts[1],parts[3]]:
                self.assertEqual(decode(base64.b64decode(part['inlineData']['data'])).size,(80,100))
            return response(png(Image.new('RGB',(80,100),region.target_rgb)))
        editor=ImageEditor(CONFIG,token_provider=lambda:'fixture',transport=transport,region_provider=lambda *args:region)
        result=editor.edit(source,reference,'BELT')
        self.assertEqual(decode(result.content).getpixel((40,10)),(1,2,3))
        self.assertEqual(decode(result.content).getpixel((40,45)),region.target_rgb)
        self.assertEqual(len(calls),1)

    def test_missing_or_multiple_images_are_unknown_no_retry(self):
        source,ref,region=fixture('SCENE')
        for value in ({},{'candidates':[]},{'candidates':[{'content':{'parts':[]}}]}):
            calls=[]
            def transport(*args): calls.append(1);return value
            editor=ImageEditor(CONFIG,token_provider=lambda:'fixture',transport=transport,region_provider=lambda *args:region)
            with self.assertRaises(TryOnError) as error: editor.edit(source,ref,'SCENE')
            self.assertTrue(error.exception.outcome_unknown)
            self.assertEqual(calls,[1])

    def test_missing_regions_never_authenticates_or_generates(self):
        source,ref,_=fixture()
        editor=ImageEditor(CONFIG,token_provider=lambda:self.fail('no authentication'),transport=lambda *args:self.fail('no call'))
        with patch.dict('os.environ',{},clear=True),self.assertRaises(TryOnError) as error:
            editor.edit(source,ref,'BELT')
        self.assertEqual(error.exception.code,'EDIT_REGION_REQUIRED')

    def test_wrong_color_is_terminal_not_retried(self):
        source,ref,region=fixture();calls=[]
        def transport(*args): calls.append(1);return response(png(Image.new('RGB',(80,100),'purple')))
        editor=ImageEditor(CONFIG,token_provider=lambda:'fixture',transport=transport,region_provider=lambda *args:region)
        with self.assertRaises(TryOnError) as error: editor.edit(source,ref,'BELT')
        self.assertEqual(error.exception.code,'EDIT_QUALITY_COLOR')
        self.assertFalse(error.exception.outcome_unknown)
        self.assertEqual(calls,[1])

    def test_invalid_kind_never_authenticates(self):
        editor=ImageEditor(CONFIG,token_provider=lambda:self.fail('no authentication'))
        with self.assertRaises(TryOnError): editor.edit(b'invalid',b'invalid','OTHER')

if __name__ == '__main__': unittest.main()
