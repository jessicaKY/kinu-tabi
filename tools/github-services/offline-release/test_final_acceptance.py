import copy
import tempfile
import unittest
from common import Stop
from final_acceptance import validate, ORIGINS
from test_integration import Harness


class FinalAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.h = Harness(self.directory.name)
        self.facts = self.h.evidence.get(self.h.final_key())['facts']

    def test_platform_alias_and_inherited_local_are_valid_without_http_retest(self):
        validate(self.facts)
        self.assertFalse(self.facts['entries'][ORIGINS[1]]['testedThisRun'])
        self.assertFalse(self.facts['entries'][ORIGINS[3]]['testedThisRun'])

    def test_old_version_and_boolean_version_rejected(self):
        for version in (1, True, '2', None):
            with self.assertRaises(Stop): validate(dict(self.facts, verificationVersion=version))

    def test_each_missing_check_prevents_complete_and_retains_lock(self):
        self.h.run_operations()
        for origin, entry in self.facts['entries'].items():
            for name, value in entry.items():
                if name in ('testedThisRun', 'mode', 'reportSha256'): continue
                with self.subTest(origin=origin, check=name):
                    facts = copy.deepcopy(self.facts); facts['entries'][origin][name] = False
                    record = self.h.evidence.get(self.h.final_key()); record['facts'] = facts
                    with self.assertRaises(Stop):
                        self.h.controller.complete(self.h.ticket, self.h.evidence.put(record), 290)
                    self.assertIsNotNone(self.h.store.read()[0]['active'])

    def test_alias_cannot_claim_http_or_canonical_inherit(self):
        for origin, tested in ((ORIGINS[1], True), (ORIGINS[0], False), (ORIGINS[3], True)):
            facts = copy.deepcopy(self.facts); facts['entries'][origin]['testedThisRun'] = tested
            with self.assertRaises(Stop): validate(facts)

    def test_missing_origin_wrong_mode_and_unreviewed_fields_rejected(self):
        facts = copy.deepcopy(self.facts); del facts['entries'][ORIGINS[2]]
        with self.assertRaises(Stop): validate(facts)
        facts = copy.deepcopy(self.facts); facts['entries'][ORIGINS[2]]['mode'] = 'full-artifact'
        with self.assertRaises(Stop): validate(facts)
        facts = copy.deepcopy(self.facts); facts['entries'][ORIGINS[1]]['httpTested'] = True
        with self.assertRaises(Stop): validate(facts)


if __name__ == '__main__': unittest.main()
