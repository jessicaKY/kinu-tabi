import json
import os
from pathlib import Path
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import patch
from PIL import Image, ImageChops
from app.edit_regions import Region, sha, png, decode, prepare_canvas, accept_candidate, load_region
from app.virtual_try_on import TryOnError


def fixture(kind='BELT', size=(80, 100)):
    source = Image.new('RGB', size, (165, 125, 175))
    # Distinctive face/foot pixels, ensuring compositing doesn't replace them.
    source.putpixel((40, 10), (1, 2, 3))
    source.putpixel((40, 95), (4, 5, 6))
    editable = Image.new('L', size, 0)
    protected = Image.new('L', size, 0)
    if kind == 'BELT':
        editable.paste(255, (20, 40, 60, 55))
        protected.paste(255, (0, 0, 80, 35))
    else:
        editable.paste(255, (0, 0, 20, 100))
        protected.paste(255, (20, 0, 80, 100))
    original = png(source)
    reference = png(Image.new('RGB', (120, 80), (175, 145, 45)))
    region = Region(sha(original), sha(reference), kind, png(editable), png(protected), True,
                    'Gold obi with small white flowers and red cord', (175, 145, 45))
    return original, reference, region


class RegionTests(unittest.TestCase):
    def test_padding_keeps_every_source_pixel_and_exact_ratio(self):
        source = Image.new('RGB', (1122, 1402), 'purple')
        mask = Image.new('L', source.size)
        canvas, guide, offset, ratio = prepare_canvas(source, mask)
        self.assertEqual(ratio, '4:5')
        self.assertEqual(canvas.size, (1124, 1405))
        restored = canvas.crop((offset[0], offset[1], offset[0]+1122, offset[1]+1402))
        self.assertEqual(restored.tobytes(), source.tobytes())
        self.assertEqual(guide.size, canvas.size)

    def test_belt_restores_face_feet_and_all_other_pixels(self):
        source, ref, region = fixture()
        original, mask = region.masks(source, ref, 'BELT')
        candidate = png(Image.new('RGB', original.size, (175, 145, 45)))
        result = decode(accept_candidate(original, candidate, mask, original.size, (0,0), 'BELT', region.target_rgb))
        for old, new, editable in zip(original.get_flattened_data(), result.get_flattened_data(), mask.get_flattened_data()):
            self.assertEqual(new, (175,145,45) if editable else old)
        self.assertEqual(result.size, original.size)

    def test_scene_retains_entire_protected_person(self):
        source, ref, region = fixture('SCENE')
        original, mask = region.masks(source, ref, 'SCENE')
        candidate = png(Image.new('RGB', original.size, 'green'))
        result = decode(accept_candidate(original, candidate, mask, original.size, (0,0), 'SCENE', None))
        for old, new, editable in zip(original.get_flattened_data(), result.get_flattened_data(), mask.get_flattened_data()):
            if not editable: self.assertEqual(new, old)
        self.assertNotEqual(result.tobytes(), original.tobytes())

    def test_rejects_wrong_ratio_unchanged_and_wrong_color(self):
        source, ref, region = fixture()
        original, mask = region.masks(source, ref, 'BELT')
        cases = [(png(Image.new('RGB',(120,80),'gold')), 'EDIT_QUALITY_RATIO'),
                 (source, 'EDIT_QUALITY_UNCHANGED'),
                 (png(Image.new('RGB',original.size,(180,135,195))), 'EDIT_QUALITY_COLOR')]
        for candidate, code in cases:
            with self.subTest(code=code), self.assertRaises(TryOnError) as error:
                accept_candidate(original,candidate,mask,original.size,(0,0),'BELT',region.target_rgb)
            self.assertEqual(error.exception.code, code)
            self.assertFalse(error.exception.outcome_unknown)

    def test_source_reference_kind_and_review_are_bound(self):
        source, ref, region = fixture()
        for changed in [replace(region,source_sha256='old'),replace(region,reference_sha256='old'),
                        replace(region,kind='SCENE'),replace(region,reviewed=False)]:
            with self.assertRaises(TryOnError) as error: changed.masks(source,ref,'BELT')
            self.assertEqual(error.exception.code,'EDIT_REGION_STALE')

    def test_rejects_overlap_wrong_size_empty_gray_and_full_masks(self):
        source, ref, region = fixture()
        bad = [replace(region,protected=region.editable),
               replace(region,editable=png(Image.new('L',(10,10),255))),
               replace(region,editable=png(Image.new('L',(80,100),0))),
               replace(region,editable=png(Image.new('L',(80,100),128))),
               replace(region,editable=png(Image.new('L',(80,100),255))),
               replace(region,target_rgb=None)]
        for value in bad:
            with self.assertRaises(TryOnError): value.masks(source,ref,'BELT')

    def test_no_mask_directory_is_closed(self):
        source, ref, _ = fixture()
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(TryOnError) as error:
            load_region(source,ref,'BELT')
        self.assertEqual(error.exception.code,'EDIT_REGION_REQUIRED')

    def test_trusted_store_hashes_and_path_boundary(self):
        source, ref, region = fixture()
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ,{'IMAGE_EDIT_REGION_DIRECTORY':directory}):
            root=Path(directory)
            (root/'edit.png').write_bytes(region.editable)
            (root/'protect.png').write_bytes(region.protected)
            data=dict(sourceSha256=sha(source),referenceSha256=sha(ref),kind='BELT',reviewed=True,
                      description=region.description,targetRgb=list(region.target_rgb),
                      editable='edit.png',editableSha256=sha(region.editable),
                      protected='protect.png',protectedSha256=sha(region.protected))
            manifest=root/(sha(source)+'-'+sha(ref)+'-BELT.json')
            manifest.write_text(json.dumps(data))
            self.assertEqual(load_region(source,ref,'BELT').editable,region.editable)
            (root/'edit.png').write_bytes(b'changed')
            with self.assertRaises(TryOnError): load_region(source,ref,'BELT')
            data['editable']='../outside.png';manifest.write_text(json.dumps(data))
            with self.assertRaises(TryOnError): load_region(source,ref,'BELT')

    def test_source_bytes_not_modified_on_rejection(self):
        source, ref, region = fixture()
        before=sha(source);original,mask=region.masks(source,ref,'BELT')
        with self.assertRaises(TryOnError):
            accept_candidate(original,png(Image.new('RGB',(120,80),'red')),mask,original.size,(0,0),'BELT',region.target_rgb)
        self.assertEqual(sha(source),before)

if __name__ == '__main__': unittest.main()
