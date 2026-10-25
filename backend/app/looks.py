"""Durable collections and current-catalog comparisons, never inventory holds."""
import json
import secrets
from typing import Annotated, Literal

from fastapi import Depends, Header, Request
from pydantic import Field, model_validator
from sqlalchemy import text

from app.booking import Id, Model, digest, fail, key_value, lock
from app.identity import member


class LookPerson(Model):
    id: Id
    role: Literal['FEMALE', 'MALE']
    kimonoId: Id
    beltId: Id | None = None
    generationId: Id | None = None
    # Original photos are not part of a saved outfit and are never returned here.
    photoId: Id | None = None


class LookInput(Model):
    planId: Id
    participants: Annotated[list[LookPerson], Field(min_length=1, max_length=3)]

    @model_validator(mode='after')
    def unique_people(self):
        if len({p.id for p in self.participants}) != len(self.participants):
            raise ValueError('旅客識別不可重複')
        if any(p.role == 'MALE' and p.beltId for p in self.participants):
            raise ValueError('男生無可選腰帶')
        return self


class CompareInput(Model):
    lookIds: Annotated[list[Id], Field(min_length=2, max_length=3)]

    @model_validator(mode='after')
    def unique_looks(self):
        if len(set(self.lookIds)) != len(self.lookIds):
            raise ValueError('請選擇不同的收藏')
        return self


def owned(conn, identifier, uid, include_deleted=False):
    row = conn.execute(text('SELECT * FROM saved_looks WHERE id=:id AND owner_uid=:uid' +
        ('' if include_deleted else ' AND deleted_at IS NULL')), {'id': identifier, 'uid': uid}).mappings().first()
    if not row:
        fail('查無本人收藏。', 404)
    return row


def current(conn, payload):
    """Selection price only: no date, inventory reservation or formal quote."""
    plan = conn.execute(text('SELECT * FROM plans WHERE id=:id'), {'id': payload['planId']}).mappings().first()
    issues, details, images, people = [], [], [], []
    if not plan or not plan['is_active']:
        issues.append('此方案已下架或無法使用')
    participants = payload['participants']
    if plan and not plan['participant_count'] <= len(participants) <= plan['max_participants']:
        issues.append('旅客人數不符合目前方案')
    if plan and plan['kind'] == 'COUPLE' and [p['role'] for p in participants[:2]] != ['FEMALE', 'MALE']:
        issues.append('情侶方案前兩位須為女生與男生')
    total = plan['price_twd'] if plan else 0
    if plan:
        details.append(plan['name'] + ' · ' + str(plan['participant_count']) + ' 人方案')
        extra = max(0, len(participants) - plan['participant_count'])
        total += extra * plan['additional_guest_price_twd']
        if extra:
            details.append('加增旅客 ' + str(extra) + ' 人')
    for i, person in enumerate(participants):
        kimono = conn.execute(text('SELECT * FROM kimonos WHERE id=:id'), {'id': person['kimonoId']}).mappings().first()
        if not kimono or not kimono['is_active'] or kimono['gender'] != person['role']:
            issues.append(f'旅客 {i+1} 的和服已下架或角色不符')
        kimono_name = kimono['name'] if kimono else '和服已移除'
        belt_name = '無可選配件' if person['role'] == 'MALE' else '基本腰帶（不加選）'
        if person.get('beltId'):
            belt = conn.execute(text('SELECT * FROM belts WHERE id=:id'), {'id': person['beltId']}).mappings().first()
            relation = conn.execute(text('SELECT is_included FROM plan_belts WHERE plan_id=:plan AND belt_id=:belt'),
                                    {'plan': payload['planId'], 'belt': person['beltId']}).mappings().first()
            if person['role'] != 'FEMALE' or not belt or not belt['is_active'] or not relation:
                issues.append(f'旅客 {i+1} 的腰帶已下架或不適用方案')
            belt_name = belt['name'] if belt else '腰帶已移除'
            if belt and relation and not relation['is_included']:
                total += belt['price_twd']
        details.append(f'旅客 {i+1}：{kimono_name} · {belt_name} · 統一尺寸')
        people.append({**person, 'kimonoName': kimono_name, 'beltName': belt_name})
        if kimono:
            from app.outfit_images import catalog_preview
            image = catalog_preview(kimono, person.get('beltId'))
            if image:
                images.append({'url': image, 'label': kimono_name + '預製搭配示意', 'kind': 'CATALOG', 'participantId': person['id']})
    if plan:
        photography = conn.execute(text('''SELECT p.name FROM photography_options p JOIN plan_photography_options r
          ON p.id=r.photography_option_id WHERE r.plan_id=:plan AND r.is_included ORDER BY p.id'''),
          {'plan': plan['id']}).scalars().all()
        details.append('內含攝影：' + ('、'.join(photography) if photography else '未包含，可於預約時加購'))
        details.extend(plan['included_services'] or [])
    return {'name': plan['name'] if plan else '已下架方案', 'planName': plan['name'] if plan else '已下架方案',
            'price': None if issues else total, 'total': None if issues else total, 'currency': 'TWD',
            'available': not issues, 'issues': issues, 'details': details, 'images': images,
            'participants': people}


def present(conn, row, now):
    value = current(conn, row['payload'])
    # A collection stores references, never private image copies or expiring URLs.
    # Images can expire/delete independently while the selection remains available.
    generations = []
    has_jobs = conn.execute(text("SELECT to_regclass('ai_try_on.jobs')")).scalar()
    for i, person in enumerate(row['payload']['participants']):
        if not person.get('generationId'):
            continue
        job = None if not has_jobs else conn.execute(text('SELECT * FROM ai_try_on.jobs WHERE id=:id AND owner_uid=:uid'),
             {'id': person['generationId'], 'uid': row['owner_uid']}).mappings().first()
        status = 'DELETED' if not job else 'EXPIRED' if job['expires_at'] <= now else job['status']
        generations.append({'participantId': person['id'], 'generationId': person['generationId'], 'status': status})
        if job and status == 'SUCCEEDED':
            from app.try_on import enabled, job_data
            if enabled():
                image = job_data(job, now).get('imageUrl')
                if image:
                    value['images'].insert(0, {'url': image, 'label': f'旅客 {i+1} 的 AI 生成結果', 'kind': 'GENERATED', 'participantId': person['id']})
    value.update(id=row['id'], lookId=row['id'], planId=row['payload']['planId'],
                 savedPrice=row['saved_total'], priceChanged=value['price'] is not None and value['price'] != row['saved_total'],
                 createdAt=row['created_at'].isoformat(), generations=generations)
    value['imageUrl'] = value['images'][0]['url'] if value['images'] else None
    return value


def install(app):
    from app.main import response
    UID = Annotated[str, Depends(member)]

    @app.middleware('http')
    async def private_collection_cache(request, call_next):
        result = await call_next(request)
        if request.url.path == '/api/plans/compare' or request.url.path.startswith('/api/looks'):
            result.headers['Cache-Control'] = 'private, no-store'
        return result

    @app.post('/api/looks', tags=['收藏'])
    def save(body: LookInput, request: Request, uid: UID, key: str | None = Header(default=None, alias='Idempotency-Key')):
        key = key_value(key)
        # Do not persist photoId or client-supplied prices/URLs.
        payload = body.model_dump(exclude_none=True)
        for person in payload['participants']:
            person.pop('photoId', None)
        fingerprint = digest({'planId': payload['planId'], 'participants': [
            {k: v for k, v in p.items() if k != 'id'} for p in payload['participants']]})
        now = request.app.state.clock()
        with request.app.state.engine.begin() as conn:
            lock(conn, 'owner:' + uid)
            previous = conn.execute(text('SELECT * FROM saved_look_requests WHERE owner_uid=:uid AND request_key=:key'),
                                    {'uid': uid, 'key': key}).mappings().first()
            if previous:
                if previous['request_hash'] != fingerprint:
                    fail('同一請求不能改變收藏內容。')
                return response(present(conn, owned(conn, previous['look_id'], uid), now))
            conn.execute(text('LOCK TABLE plans,kimonos,belts,plan_belts,plan_photography_options,photography_options IN SHARE MODE'))
            value = current(conn, payload)
            if value['issues']:
                fail('；'.join(value['issues']), 422)
            for person in payload['participants']:
                if person.get('generationId'):
                    job = conn.execute(text('''SELECT j.*,s.role FROM ai_try_on.jobs j JOIN ai_try_on.sessions s ON s.id=j.session_id
                      WHERE j.id=:id AND j.owner_uid=:uid'''), {'id': person['generationId'], 'uid': uid}).mappings().first()
                    if not job:
                        fail('查無本人生成圖。', 404)
                    if job.get('source', 'WEBSITE') == 'MCP':
                        fail('MCP 生成圖不加入網站收藏。', 422)
                    if job.get('product_reference') and job['product_reference'].get('beltId') != person.get('beltId'):
                        fail('生成圖與所選腰帶不一致。', 422)
                    if job['status'] != 'SUCCEEDED' or job['expires_at'] <= now or job['kimono_id'] != person['kimonoId'] or job['role'] != person['role']:
                        fail('生成圖已失效或與所選和服不符；請移除生成圖後再收藏。', 422)
            existing = conn.execute(text('SELECT * FROM saved_looks WHERE owner_uid=:uid AND fingerprint=:hash AND deleted_at IS NULL'),
                                    {'uid': uid, 'hash': fingerprint}).mappings().first()
            identifier = existing['id'] if existing else 'KL' + secrets.token_hex(12)
            if not existing:
                conn.execute(text('''INSERT INTO saved_looks(id,owner_uid,payload,fingerprint,saved_total,created_at)
                  VALUES(:id,:uid,CAST(:payload AS jsonb),:hash,:total,:now)'''),
                  {'id': identifier, 'uid': uid, 'payload': json.dumps(payload), 'hash': fingerprint, 'total': value['price'], 'now': now})
            conn.execute(text('INSERT INTO saved_look_requests VALUES(:uid,:key,:hash,:id)'),
                         {'uid': uid, 'key': key, 'hash': fingerprint, 'id': identifier})
            return response(present(conn, owned(conn, identifier, uid), now))

    @app.get('/api/looks', tags=['收藏'])
    def listing(request: Request, uid: UID):
        with request.app.state.engine.connect() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            rows = conn.execute(text('SELECT * FROM saved_looks WHERE owner_uid=:uid AND deleted_at IS NULL ORDER BY created_at DESC,id'), {'uid': uid}).mappings()
            return response([present(conn, row, request.app.state.clock()) for row in rows])

    @app.get('/api/looks/{identifier}', tags=['收藏'])
    def detail(identifier: str, request: Request, uid: UID):
        with request.app.state.engine.connect() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            return response(present(conn, owned(conn, identifier, uid), request.app.state.clock()))

    @app.delete('/api/looks/{identifier}', tags=['收藏'])
    def delete(identifier: str, request: Request, uid: UID):
        with request.app.state.engine.begin() as conn:
            lock(conn, 'owner:' + uid)
            owned(conn, identifier, uid, include_deleted=True)
            # Erase references immediately; a tombstone prevents replay from resurrecting it.
            conn.execute(text("UPDATE saved_looks SET payload='{}'::jsonb,deleted_at=COALESCE(deleted_at,:now) WHERE id=:id AND owner_uid=:uid"),
                         {'id': identifier, 'uid': uid, 'now': request.app.state.clock()})
        return response({'deleted': True})

    @app.post('/api/plans/compare', tags=['收藏比較'])
    def compare(body: CompareInput, request: Request, uid: UID):
        with request.app.state.engine.connect() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            # Validate ownership of all items before building any response.
            rows = [owned(conn, identifier, uid) for identifier in body.lookIds]
            return response({'items': [present(conn, row, request.app.state.clock()) for row in rows],
                             'message': '目前搭配小計；收藏與比較不保留庫存，正式總價以預約報價為準。'})
