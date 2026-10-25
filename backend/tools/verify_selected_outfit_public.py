"""Only public GETs: verify deployed preset bytes and backward-compatible URLs."""
import hashlib,json
from pathlib import Path
from urllib.request import urlopen
ROOT=Path(__file__).resolve().parents[1]
checks=[]
for origin in ['https://www.jessicakylin.com','https://kinu-tabi.vercel.app']:
 with urlopen(origin+'/api/health',timeout=30) as r:health=json.load(r)
 assert health['data']['schemaVersion']=='0018_selected_outfit_reference'
 with urlopen(origin+'/api/try-on/garments',timeout=30) as r:rows=json.load(r)['data']
 count=0
 for row in rows:
  if row['gender']!='FEMALE':continue
  assert len(row['outfitPreviews'])==4
  for ref in row['outfitPreviews']:
   with urlopen(origin+ref['imageUrl'],timeout=30) as r:content=r.read();mime=r.headers.get('content-type','')
   assert 'image/png' in mime and hashlib.sha256(content).hexdigest()==ref['sha256']
   count+=1
 assert count==12
 checks.append({'origin':origin,'schema':health['data']['schemaVersion'],'presetImagesHashVerified':count})
proof={'passed':True,'googleCalls':0,'payments':0,'holds':0,'checks':checks}
(ROOT/'docs/selected-outfit-public-readonly-2026-10-23.json').write_text(json.dumps(proof,indent=2)+'\n')
print(json.dumps(proof))
