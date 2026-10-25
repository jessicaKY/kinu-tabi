"""Acceptance guards for the isolated browser -> waiting MCP tool handoff."""
import asyncio
from copy import deepcopy
import json
import time
import unittest
from unittest.mock import AsyncMock, patch
import httpx
from mcp.server.mcpserver.exceptions import ToolError
import selection_bridge as bridge
from preview_server import app


def available():
    return {'stockChecked': True, 'slotStatus': 'AVAILABLE', 'availableTimes': ['09:00'],
        'checkedAt': '2026-10-25T13:00:00+09:00', 'items': [
            {'id': 'f1', 'name': '女款紅花', 'gender': 'FEMALE', 'remainingQuantity': 1,
             'variants': [{'beltId': None, 'name': '基本腰帶', 'remainingQuantity': None},
                          {'beltId': 'b1', 'name': '金色腰帶', 'remainingQuantity': 1}]},
            {'id': 'm1', 'name': '男款細點', 'gender': 'MALE', 'remainingQuantity': 1,
             'variants': [{'beltId': None, 'name': '基本搭配', 'remainingQuantity': None}]}]}


class SelectionBridgeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        bridge.sessions.clear()
        self.mock = AsyncMock(side_effect=lambda *a, **k: deepcopy(available()))
        self.patcher = patch.object(bridge, 'options', self.mock)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.payload = {'storeId': 'store-kyoto-gion', 'date': '2026-12-25', 'participants': [
            {'role': 'FEMALE', 'kimonoId': 'f1', 'beltId': 'b1'},
            {'role': 'MALE', 'kimonoId': 'm1', 'beltId': None}]}

    async def start(self, **kw):
        data = (await bridge.start_outfit_selection('store-kyoto-gion', '2026-12-25', 2,
            ['FEMALE', 'MALE'], **kw)).structured_content
        return data['selection_id']

    async def test_real_wait_resolves_only_after_fresh_confirmation(self):
        sid = await self.start()
        waiting = asyncio.create_task(bridge.wait_for_outfit_selection(sid, 5))
        await asyncio.sleep(0)
        self.assertFalse(waiting.done())
        selected = await bridge.accept_selection(sid, self.payload)
        result = (await waiting).structured_content
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['selection']['participants'][0]['beltName'], '金色腰帶')
        self.assertIsNone(selected['participants'][1]['beltId'])
        self.assertFalse(selected['holdsInventory'])
        self.assertIsNone(selected['photography'])
        self.assertEqual(self.mock.await_count, 2)  # start + a NEW check on confirm

    async def test_sessions_do_not_receive_each_others_selection(self):
        a, b = await self.start(), await self.start()
        self.assertNotEqual(a, b)
        await bridge.accept_selection(a, self.payload)
        self.assertIsNone(bridge.get_session(b)['result'])
        self.assertFalse(bridge.get_session(b)['event'].is_set())
        with self.assertRaises(ToolError):
            bridge.get_session('not-a-session')

    async def test_pending_is_not_completion_and_can_keep_waiting(self):
        sid = await self.start()
        reply = (await bridge.wait_for_outfit_selection(sid, 1)).structured_content
        self.assertEqual(reply['status'], 'pending')
        self.assertIsNone(bridge.get_session(sid)['result'])
        await bridge.accept_selection(sid, self.payload)
        reply = (await bridge.wait_for_outfit_selection(sid, 1)).structured_content
        self.assertEqual(reply['status'], 'completed')

    async def test_plain_homepage_never_attaches_another_conversation(self):
        await self.start()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
            page = await client.get('/')
            self.assertIn('const selectionSession=null;', page.text)

    async def test_chosen_time_must_still_be_future_and_have_party_capacity(self):
        with self.assertRaisesRegex(ToolError, '時段'):
            await self.start(selected_time='08:00')
        sid = await self.start(selected_time='09:00')
        data = available(); data['availableTimes'] = ['09:30']
        self.mock.side_effect = None; self.mock.return_value = data
        with self.assertRaisesRegex(ToolError, '原選時段'):
            await bridge.accept_selection(sid, self.payload)
        self.assertFalse(bridge.get_session(sid)['event'].is_set())

    async def test_changing_day_clears_old_time_instead_of_assuming_it(self):
        sid = await self.start(selected_time='09:00')
        self.payload['date'] = '2026-12-26'
        data = await bridge.accept_selection(sid, self.payload)
        self.assertIsNone(data['selectedTime'])

    async def test_combined_last_piece_cannot_be_selected_twice(self):
        sid = await self.start()
        self.payload['participants'][1] = dict(self.payload['participants'][0])
        with self.assertRaisesRegex(ToolError, '庫存不足'):
            await bridge.accept_selection(sid, self.payload)
        self.assertFalse(bridge.get_session(sid)['event'].is_set())

    async def test_full_unknown_or_query_failure_never_acknowledges_success(self):
        sid = await self.start()
        for status in ['FULL', 'CLOSED', 'UNKNOWN', 'NOT_OPEN']:
            data = available(); data['slotStatus'] = status
            self.mock.side_effect = None; self.mock.return_value = data
            with self.assertRaises(ToolError):
                await bridge.accept_selection(sid, self.payload)
        self.mock.side_effect = ToolError('庫存查詢失敗')
        with self.assertRaisesRegex(ToolError, '查詢失敗'):
            await bridge.accept_selection(sid, self.payload)
        self.assertIsNone(bridge.get_session(sid)['result'])

    async def test_male_accessory_and_wrong_role_rejected(self):
        sid = await self.start()
        self.payload['participants'][1]['beltId'] = 'b1'
        with self.assertRaises(ToolError):
            await bridge.accept_selection(sid, self.payload)
        self.payload['participants'][1]['beltId'] = None
        self.payload['participants'][1]['role'] = 'FEMALE'
        with self.assertRaises(ToolError):
            await bridge.accept_selection(sid, self.payload)

    async def test_expired_and_double_confirm_cannot_overwrite(self):
        sid = await self.start()
        await bridge.accept_selection(sid, self.payload)
        with self.assertRaises(ToolError):
            await bridge.accept_selection(sid, self.payload)
        bridge.sessions[sid]['expires'] = time.monotonic() - 1
        with self.assertRaisesRegex(ToolError, '到期'):
            await bridge.wait_for_outfit_selection(sid, 1)

    async def test_browser_submit_origin_and_size_guards(self):
        sid = await self.start()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
            r = await client.post('/selection/' + sid + '/submit', json=self.payload,
                headers={'Origin': 'https://unrelated.invalid'})
            self.assertEqual(r.status_code, 403)
            r = await client.post('/selection/' + sid + '/submit', content='x'*17000)
            self.assertEqual(r.status_code, 413)
            r = await client.post('/selection/' + sid + '/submit', json=self.payload,
                headers={'Origin': 'http://127.0.0.1:58736'})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()['status'], 'completed')

    async def test_actual_tool_rejects_past_date_before_network(self):
        self.patcher.stop()
        with self.assertRaisesRegex(ToolError, '已過'):
            await bridge.options('store-kyoto-gion', '2000-01-01', 2)


if __name__ == '__main__':
    unittest.main()
