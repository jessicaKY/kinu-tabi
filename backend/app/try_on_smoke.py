"""Explicit one-image provider experiment, separate from member job accounting."""
import argparse
from pathlib import Path
import sys

from app.virtual_try_on import MAX_IMAGE_BYTES, TryOnConfig, TryOnError, VirtualTryOn, image_mime


def read_image(path):
    with Path(path).open('rb') as source:
        content = source.read(MAX_IMAGE_BYTES + 1)
    image_mime(content)
    return content


def main():
    parser = argparse.ArgumentParser(description='Google Try-On 單次技術驗證；預設只檢查，不上傳或生圖。')
    parser.add_argument('--person', required=True)
    parser.add_argument('--garment', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--execute', action='store_true',
                        help='確認有素材處理同意；上傳兩張圖至 Google，送出一次可能計費的生成')
    args = parser.parse_args()
    output = Path(args.output)
    try:
        config = TryOnConfig.from_environment()
        person, garment = read_image(args.person), read_image(args.garment)
        if output.suffix.lower() not in ('.png', '.jpg', '.jpeg'):
            raise TryOnError('OUTPUT_INVALID', '輸出副檔名須為 .png／.jpg／.jpeg。')
        if output.exists() or not output.parent.is_dir():
            raise TryOnError('OUTPUT_INVALID', '輸出檔已存在，或輸出資料夾不存在。')
        if not args.execute:
            print('本機設定與圖片封裝檢查通過；未驗證 Google 權限，未上傳、未生成。')
            return 0
        # Reserve a private output before sending a potentially billable request.
        with output.open('xb') as target:
            output.chmod(0o600)
            image = VirtualTryOn(config).generate(person, garment)
            expected = 'image/png' if output.suffix.lower() == '.png' else 'image/jpeg'
            target.write(image.content)
            if image.mime_type != expected:
                print('結果已保存，但實際格式為 ' + image.mime_type + '，請調整副檔名，無須重送。')
        print('已完成一次 Google 試穿，結果已保存；這是技術驗證，不是會員功能驗收。')
        return 0
    except (TryOnError, OSError) as exc:
        if isinstance(exc, TryOnError):
            print(f'{exc.code}: {exc}', file=sys.stderr)
            if exc.outcome_unknown:
                print('請勿自動重送：供應商可能已處理或計費。', file=sys.stderr)
        else:
            print('本機圖片讀寫失敗，請檢查路徑與權限。', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
