import unittest
from unittest.mock import AsyncMock, patch
import httpx
import local_service


class StartupGuards(unittest.IsolatedAsyncioTestCase):
    async def test_existing_healthy_preview_is_reused_without_launch(self):
        with patch.object(local_service, 'healthy', AsyncMock(return_value=True)), \
             patch.object(local_service.subprocess, 'Popen') as spawn:
            result = await local_service.ensure_local_service()
            self.assertFalse(result['started'])
            spawn.assert_not_called()

    async def test_unrelated_service_never_gets_replaced(self):
        client = AsyncMock()
        client.get.return_value = httpx.Response(200, json={'application': 'unrelated'})
        with patch.object(local_service.httpx, 'AsyncClient') as factory, \
             patch.object(local_service.subprocess, 'Popen') as spawn:
            factory.return_value.__aenter__.return_value = client
            with self.assertRaisesRegex(RuntimeError, '不會覆蓋'):
                await local_service.ensure_local_service()
            spawn.assert_not_called()

    async def test_service_timeout_is_not_misread_as_unoccupied_port(self):
        client = AsyncMock()
        client.get.side_effect = httpx.ReadTimeout('busy')
        with patch.object(local_service.httpx, 'AsyncClient') as factory, \
             patch.object(local_service.subprocess, 'Popen') as spawn:
            factory.return_value.__aenter__.return_value = client
            with self.assertRaises(httpx.ReadTimeout):
                await local_service.ensure_local_service()
            spawn.assert_not_called()


if __name__ == '__main__':
    unittest.main()
