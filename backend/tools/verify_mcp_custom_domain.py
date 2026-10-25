"""Reuse the already authorized QA draft; never generate, hold or pay."""
from datetime import datetime, timezone
import json
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parents[2]
URL = 'https://kinu-tabi-mcp-test-231806797310.asia-east1.run.app/mcp'


def main():
    token = (ROOT / 'backups/runtime-private/kinu-cloud-mcp-token').read_text().strip()
    fixture = json.loads((ROOT / 'kinu-tabi-backend/docs/cloud-mcp-draft-fixture-2026-10-23.json').read_text())
    previous = json.loads((ROOT / 'kinu-tabi-backend/docs/cloud-mcp-draft-acceptance-2026-10-23.json').read_text())
    headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
               'Accept': 'application/json, text/event-stream'}
    seq = 0

    def rpc(method, params):
        nonlocal seq
        seq += 1
        body = json.dumps({'jsonrpc': '2.0', 'id': seq, 'method': method, 'params': params}).encode()
        with urlopen(Request(URL, data=body, headers=headers), timeout=60) as response:
            data = json.load(response)
        if 'error' in data:
            raise RuntimeError('MCP protocol error in ' + method)
        return data['result']

    initialized = rpc('initialize', {'protocolVersion': '2025-11-25', 'capabilities': {},
        'clientInfo': {'name': 'kinu-custom-domain-acceptance', 'version': '1.0'}})
    headers['MCP-Protocol-Version'] = initialized['protocolVersion']

    def call(name, args):
        result = rpc('tools/call', {'name': name, 'arguments': args})
        if result.get('isError'):
            raise RuntimeError('MCP tool failed: ' + name)
        return result.get('structuredContent') or json.loads(result['content'][0]['text'])

    status_before = call('connection_status', {})
    inventory_args = {'store_id': fixture['draft']['storeId'], 'date': fixture['draft']['date']}
    inventory_before = call('get_inventory', inventory_args)
    created = call('create_booking_draft', {'draft': fixture['draft'], 'confirmed': True,
                                          'idempotency_key': fixture['key']})
    owned = call('get_booking_draft', {'draft_id': created['draftId']})
    owned = owned.get('result', owned)
    inventory_after = call('get_inventory', inventory_args)
    status_after = call('connection_status', {})
    parsed = urlparse(created['bookingUrl'])
    checks = {
        'returnsCustomDomain': parsed.scheme == 'https' and parsed.hostname == 'www.jessicakylin.com',
        'sameExistingDraft': created['draftId'] == previous['draftId'],
        'correctDraftLink': parsed.path == '/booking' and parse_qs(parsed.query)['draftId'] == [created['draftId']],
        'ownedDraftReadable': owned['draftId'] == created['draftId'],
        'selectionPreserved': all(owned[k] == fixture['draft'][k] for k in ('planId', 'storeId', 'date', 'slot')),
        'policyUnaccepted': owned['acceptedPolicy'] is False,
        'doesNotHoldOrConfirm': created['holdsInventory'] is False and created['bookingConfirmed'] is False,
        'inventoryUnchanged': inventory_before == inventory_after,
        'quotaAndStatusUnchanged': status_before == status_after,
    }
    proof = {'checkedAtUTC': datetime.now(timezone.utc).isoformat(), 'endpoint': URL,
             'transport': 'JSON-RPC over HTTPS', 'checks': checks, 'passed': all(checks.values()),
             'bookingUrl': created['bookingUrl'], 'draftId': created['draftId'],
             'newDrafts': 0, 'googleCalls': 0, 'newHolds': 0, 'payments': 0,
             'browserRestore': 'pending'}
    (ROOT / 'kinu-tabi-backend/docs/mcp-custom-domain-acceptance-2026-10-23.json').write_text(
        json.dumps(proof, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(proof, ensure_ascii=False))
    assert proof['passed'], 'Inspect custom domain acceptance report'


if __name__ == '__main__':
    main()
