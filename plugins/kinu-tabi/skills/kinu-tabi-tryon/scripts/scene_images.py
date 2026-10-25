"""Read official scene metadata; display only byte-verified installed scene images."""
from pathlib import Path
from urllib.request import urlopen
import argparse,hashlib,json
ROOT=Path(__file__).resolve().parents[1]
ORIGIN='https://www.jessicakylin.com'
def choices(data,scene_id=None):
    bundled={r['id']:r for r in json.loads((ROOT/'assets/scenes/manifest.json').read_text())}
    values=[]
    for row in data['assets']:
        if row['kind']!='SCENE' or (scene_id is not None and row['id']!=scene_id):continue
        local=bundled.get(row['id']);path=(ROOT/'assets/scenes'/local['file']).resolve()if local else None
        if not path or path.parent!=(ROOT/'assets/scenes').resolve()or row['sha256']!=local['sha256']or hashlib.sha256(path.read_bytes()).hexdigest()!=row['sha256']:
            raise ValueError('官網場景與已安裝素材不符，請查看官網 AI 試穿頁；不展示替代圖片。')
        values.append({'id':row['id'],'name':row['name'],'path':str(path),'markdown':'!['+row['name']+'｜官網AI合成背景素材](<'+str(path)+'>)'})
    if not values:raise ValueError('查無已確認的官網場景。')
    return {'enabled':data['enabled'],'scenes':values,'quotaCost':0,'generationCreated':False,'note':'AI合成背景，不代表已安排的實際外拍地點。'}
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--scene-id');args=parser.parse_args()
    try:
        with urlopen(ORIGIN+'/api/try-on/edit-options',timeout=25)as response:data=json.load(response)['data']
        print(json.dumps(choices(data,args.scene_id),ensure_ascii=False))
    except Exception as error:
        print(json.dumps({'imageAvailable':False,'errorKind':type(error).__name__,'customerPageUrl':ORIGIN+'/try-on','generationCreated':False,'quotaCost':0},ensure_ascii=False));raise SystemExit(1)from None
