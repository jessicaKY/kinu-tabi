"""Explicitly authorized QA draft only: no hold, quote, payment, mail or AI."""
import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parents[2]
URL = 'https://kinu-tabi-mcp-test-231806797310.asia-east1.run.app/mcp'
PROOF = ROOT / 'kinu-tabi-backend/docs/cloud-mcp-draft-acceptance-2026-10-23.json'


async def main():
    token = (ROOT / 'backups/runtime-private/kinu-cloud-mcp-token').read_text().strip()
    proof = {'checkedAtUTC': datetime.now(timezone.utc).isoformat(), 'endpoint': URL,
             'googleCalls': 0, 'payments': 0, 'holdsCreated': 0, 'bookingConfirmed': False,
             'checks': {}}
    previous = json.loads(PROOF.read_text()) if PROOF.exists() else {}
    def unwrap(value):
        return value.get('result', value) if isinstance(value, dict) else value
    async with httpx2.AsyncClient(headers={'Authorization': 'Bearer ' + token}, timeout=60) as http:
        async with streamable_http_client(URL, http_client=http) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                async def call(name, args):
                    result = await session.call_tool(name, args)
                    if result.is_error:
                        raise RuntimeError(name + ': ' + str(result.content[0].text)[:350])
                    return result.structured_content or json.loads(result.content[0].text)
                await call('connection_status', {})
                start = datetime.now(timezone(timedelta(hours=9))).date() + timedelta(days=1)
                availability = await call('get_availability', {'store_id': 'store-tokyo-asakusa',
                    'from_date': str(start), 'to_date': str(start + timedelta(days=14)), 'party_size': 1})
                selected = next(s for s in availability['slots'] if s['bookingEnabled'] and s['remainingCapacity'] > 0)
                state_path = ROOT / 'kinu-tabi-backend/docs/cloud-mcp-draft-fixture-2026-10-23.json'
                if state_path.exists():
                    fixture = json.loads(state_path.read_text())
                else:
                    fixture = {'key': 'qa-mcp-draft-20261023-001', 'draft': {
                        'planId': 'plan-classic', 'city': 'tokyo', 'storeId': 'store-tokyo-asakusa',
                        'date': selected['date'], 'slot': selected['id'], 'photography': False,
                        'participants': [{'participantId': 'qa-mcp-20261023', 'role': 'FEMALE',
                                          'kimonoId': 'kimono-female-202610-f2'}],
                        'name': 'MCP QA 測試草稿（非預約）', 'email': 'mcp-qa@example.invalid',
                        'phone': '+886900000000', 'acceptedPolicy': False}}
                    state_path.write_text(json.dumps(fixture, ensure_ascii=False, indent=2) + '\n')
                args = {'draft': fixture['draft'], 'confirmed': True, 'idempotency_key': fixture['key']}
                inventory_args = {'store_id': fixture['draft']['storeId'], 'date': fixture['draft']['date']}
                before = await call('get_inventory', inventory_args)
                created = await call('create_booking_draft', args)
                repeated = await call('create_booking_draft', args)
                restored = unwrap(await call('get_booking_draft', {'draft_id': created['draftId']}))
                after = await call('get_inventory', inventory_args)
                checks = proof['checks']
                checks['idempotentSameDraft'] = created['draftId'] == repeated['draftId']
                checks['ownedDraftRead'] = restored['draftId'] == created['draftId']
                checks['policyNotAccepted'] = restored['acceptedPolicy'] is False
                checks['selectionPreserved'] = all(restored[k] == fixture['draft'][k]
                    for k in ('planId', 'city', 'storeId', 'date', 'slot'))
                checks['kimonoPreserved'] = restored['participants'][0]['kimonoId'] == 'kimono-female-202610-f2'
                checks['inventoryUnchanged'] = before == after
                checks['explicitNoHold'] = created['holdsInventory'] is False and created['bookingConfirmed'] is False
                denied = await session.call_tool('create_booking_draft', {**args, 'confirmed': False})
                checks['unconfirmedRejected'] = denied.is_error
                denied = await session.call_tool('create_booking_draft',
                    {**args, 'draft': {**fixture['draft'], 'acceptedPolicy': True}})
                checks['policyAcceptanceRejected'] = denied.is_error
                denied = await session.call_tool('get_booking_draft', {'draft_id': 'qa-nonexistent-20261023'})
                checks['unknownDraftRejected'] = denied.is_error
                parsed = urlparse(created['bookingUrl'])
                checks['websiteDraftLink'] = parsed.path == '/booking' and parse_qs(parsed.query)['draftId'] == [created['draftId']]
                proof.update({'draftId': created['draftId'], 'returnedBookingUrl': created['bookingUrl'],
                    'customDomainBookingUrl': 'https://www.jessicakylin.com' + parsed.path + '?' + parsed.query,
                    'returnsCustomDomain': parsed.hostname == 'www.jessicakylin.com',
                    'date': fixture['draft']['date'], 'slot': fixture['draft']['slot'],
                    'passedSDKChecks': all(checks.values()), 'browserRestore': previous.get('browserRestore', 'pending')})
                PROOF.write_text(json.dumps(proof, ensure_ascii=False, indent=2) + '\n')
                print(json.dumps(proof, ensure_ascii=False))
                assert all(checks.values()), 'One or more SDK checks failed; inspect evidence'


if __name__ == '__main__':
    asyncio.run(main())
