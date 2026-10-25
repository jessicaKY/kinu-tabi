import base64
import hashlib
import json
from pathlib import Path
import unittest
from PIL import Image
import importlib.util
SPEC = importlib.util.spec_from_file_location('scene_editor_candidate', Path(__file__).resolve().parents[2]/'output/scene-website-20261024/backend/app/image_edit.py')
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
ImageEditor = MODULE.ImageEditor
from app.edit_regions import decode, png
from test_edit_regions import fixture
from test_image_edit import CONFIG, response

ROOT = Path(__file__).resolve().parents[1] / 'data/try-on-edit-assets'

class SceneBackgroundTests(unittest.TestCase):
    def test_approved_assets_and_prompts(self):
        rows = [r for r in json.loads((ROOT/'manifest.json').read_text()) if r['kind']=='SCENE']
        self.assertEqual({r['name'] for r in rows}, {'櫻花小徑', '寺院庭園'})
        for row in rows:
            content = (ROOT/row['file']).read_bytes()
            self.assertEqual(hashlib.sha256(content).hexdigest(), row['sha256'])
            self.assertEqual(decode(content).size, (1536, 1024))
            source, _, region = fixture('SCENE')
            from dataclasses import replace
            region = replace(region, reference_sha256=row['sha256'])
            calls = []
            def transport(url, token, payload):
                calls.append(payload)
                parts = payload['contents'][0]['parts']
                self.assertIn(row['compositionPrompt'], parts[0]['text'])
                self.assertEqual(base64.b64decode(parts[2]['inlineData']['data']), content)
                return response(png(Image.new('RGB', (80,100), 'green')))
            result = ImageEditor(CONFIG, token_provider=lambda:'test', transport=transport).edit(source, content, 'SCENE', scene_instruction=row['compositionPrompt'])
            self.assertEqual(len(calls), 1)
            original, output = decode(source), decode(result.content)
            self.assertEqual(output.size, (80,100))
            self.assertIn('Preserve the exact face', calls[0]['contents'][0]['parts'][0]['text'])

if __name__ == '__main__': unittest.main()
