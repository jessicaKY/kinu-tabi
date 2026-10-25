"""Build the credential-free, project-scoped Codex package from explicit sources."""
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugins/kinu-tabi'
OUTPUT = ROOT / 'react/public/assets/kinu-tabi-plugin.zip'
PLUGIN_FILES = ['.codex-plugin/plugin.json', 'skills/kinu-tabi-booking/SKILL.md', 'skills/kinu-tabi-booking/scripts/booking_link.py', 'skills/kinu-tabi-booking/scripts/public_catalog.py', 'skills/kinu-tabi-booking/scripts/stock_check.py', 'skills/kinu-tabi-booking/scripts/catalog_images.py']
DIST_FILES = ['AGENTS.md', 'README.md', 'mcp.json', '.gitignore', '.codex/config.toml', '.agents/plugins/marketplace.json']

def build(output=OUTPUT):
    connection = json.loads((ROOT / 'plugin-distribution/mcp.json').read_text())
    assert connection['mcpServers']['kinu-tabi']['headers']['Authorization'] == 'Bearer REPLACE_WITH_YOUR_PRIVATE_TOKEN', 'Never distribute a configured member token'
    files = [(PLUGIN / name, name) for name in PLUGIN_FILES]
    assets = PLUGIN / 'skills/kinu-tabi-booking/assets/chat-previews'
    files += [(path, str(path.relative_to(PLUGIN))) for path in assets.iterdir() if path.suffix in ('.jpg', '.json')]
    assert len(list(assets.glob('*.jpg'))) == 15, 'All existing preview assets must ship with the plugin'
    files += [(ROOT / 'plugin-distribution' / name, name) for name in DIST_FILES]
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for source, target in sorted(files, key=lambda item: item[1]):
            body = source.read_bytes()
            if re.search(rb'ktm_[A-Za-z0-9_-]{43}', body):
                raise ValueError('Credential-shaped data cannot be packaged')
            info = zipfile.ZipInfo('kinu-tabi-codex/' + target, date_time=(2026, 10, 24, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100600 << 16 if target == 'mcp.json' else 0o100644 << 16
            archive.writestr(info, body)
    return output

if __name__ == '__main__':
    print(build())
