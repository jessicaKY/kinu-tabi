"""Decode/normalize synthetic images only; no provider or database."""
from io import BytesIO
import unittest
from fastapi import HTTPException
from PIL import Image
from app.try_on_images import normalize

class PhotoChecks(unittest.TestCase):
    def image(self,format='PNG',size=(256,400)):
        data=BytesIO();Image.new('RGB',size,'white').save(data,format);return data.getvalue()
    def rejected(self,content,message):
        with self.assertRaises(HTTPException) as exc:normalize(content)
        self.assertEqual(exc.exception.status_code,422);self.assertIn(message,exc.exception.detail)
    def test_size_and_empty(self):
        self.rejected(b'','10 MB');self.rejected(b'x'*10485761,'10 MB')
    def test_decode_and_format(self):
        self.rejected(b'not-an-image','無法解碼');self.rejected(self.image('GIF'),'僅支援')
    def test_dimensions(self):self.rejected(self.image(size=(255,400)),'至少 256px')
    def test_animation(self):
        data=BytesIO();Image.new('RGB',(300,400),'red').save(data,'PNG',save_all=True,append_images=[Image.new('RGB',(300,400),'blue')],duration=100,loop=0)
        self.rejected(data.getvalue(),'靜態照片')
    def test_heic_and_jpeg_normalization(self):
        import pillow_heif
        data=BytesIO();pillow_heif.from_pillow(Image.new('RGB',(300,400),'white')).save(data)
        with Image.open(BytesIO(normalize(data.getvalue()))) as result:self.assertEqual(result.format,'JPEG');self.assertEqual(result.size,(300,400))
    def test_orientation_and_metadata(self):
        data=BytesIO();exif=Image.Exif();exif[274]=6;exif[270]='private metadata'
        Image.new('RGB',(300,400),'white').save(data,'JPEG',exif=exif)
        with Image.open(BytesIO(normalize(data.getvalue()))) as result:self.assertEqual(result.size,(400,300));self.assertFalse(result.getexif())

if __name__=='__main__':unittest.main()
