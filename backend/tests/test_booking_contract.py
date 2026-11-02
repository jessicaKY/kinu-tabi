import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from app.main import create_app

CONTRACTS = Path(__file__).resolve().parents[2] / "tools/contracts"
with patch.object(sys, "path", [str(CONTRACTS), *sys.path]):
    from booking_schema import booking_schema


class BookingContractTests(unittest.TestCase):
    def test_booking_requests_match_reviewed_snapshot(self):
        expected = json.loads((CONTRACTS / "booking-openapi.json").read_text())
        self.assertEqual(booking_schema(create_app().openapi()), expected)
