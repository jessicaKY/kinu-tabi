"""Permission-only tests: fake identities/DB, no Firebase, payments or data writes."""
import re
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock
from fastapi import HTTPException
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from app.identity import member, require_verified_email
from app.lifecycle import staff
from app.main import create_app


def protected(dependant):
    return dependant.call in (member, staff) or any(protected(child) for child in dependant.dependencies)


class MemberVerificationTests(unittest.TestCase):
    def test_verified_boolean_required(self):
        require_verified_email(True)
        for value in (False, None, 0, 1, 'true'):
            with self.subTest(value=value), self.assertRaises(HTTPException) as error:
                require_verified_email(value)
            self.assertEqual(error.exception.status_code, 403)

    def test_unverified_rejected_before_private_database_access(self):
        engine = MagicMock()
        request = SimpleNamespace(headers={'authorization': 'Bearer fake-token'},
            app=SimpleNamespace(state=SimpleNamespace(engine=engine,
                identity_verifier=lambda token: {'sub': 'test-only', 'email_verified': False})))
        with self.assertRaises(HTTPException) as error:
            member(request)
        self.assertEqual(error.exception.status_code, 403)
        engine.connect.assert_not_called()

    def test_every_existing_private_endpoint_rejects_unverified_and_guest(self):
        app = create_app(engine=MagicMock())
        app.state.engine = MagicMock()
        app.state.identity_verifier = lambda token: {'sub': 'test-only', 'email_verified': False}
        # No lifespan or real database is started by this client.
        client = TestClient(app)
        count = 0
        for route in app.routes:
            if not isinstance(route, APIRoute):
                continue
            if not protected(route.dependant):
                continue
            path = re.sub(r'\{[^}]+\}', 'verification-check', route.path)
            for method in route.methods:
                with self.subTest(method=method, path=route.path):
                    self.assertEqual(client.request(method, path, json={},
                        headers={'Authorization': 'Bearer fake-token'}).status_code, 403)
                    self.assertEqual(client.request(method, path, json={}).status_code, 401)
                count += 1
        self.assertGreater(count, 30)
        print(f'Checked {count} private method/path pairs: guest 401, unverified 403.')

    def test_public_catalog_does_not_require_member_identity(self):
        app = create_app(engine=MagicMock())
        paths = {'/api/plans', '/api/stores', '/api/kimonos', '/api/belts',
                 '/api/photography-options', '/api/stores/{store_id}/availability'}
        seen = set()
        for route in app.routes:
            if isinstance(route, APIRoute) and route.path in paths:
                self.assertFalse(protected(route.dependant), route.path)
                seen.add(route.path)
        self.assertEqual(seen, paths)


if __name__ == '__main__':
    unittest.main()
