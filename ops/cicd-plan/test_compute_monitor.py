import unittest
from compute_monitor import observation, eligible_sku


class ReconciliationTests(unittest.TestCase):
    def test_lfs_summary_and_detail_labels_do_not_consume_compute(self):
        action = dict(product='Actions', sku='actions_linux', grossAmount=0.036,
                      discountAmount=0.036, netAmount=0, repositoryName='private', date='2026-11-02')
        detail = [dict(product='git_lfs', sku='Git LFS '+kind, grossAmount=2,
                       discountAmount=2, netAmount=0, date='2026-11-02') for kind in ('storage', 'bandwidth')]
        summary_lfs = [dict(row, product='Git LFS', sku='git_lfs_'+kind)
                       for row,kind in zip(detail, ('storage', 'bandwidth'))]
        report = dict(source='local-fixture', account='jessicaKY', accountPlan='free',
                      observedAt='2026-11-02T16:23:00+00:00', usageItems=[action,*detail])
        summary = dict(user='jessicaKY', timePeriod=dict(year=2026, month=11),
                       usageItems=[action,*summary_lfs])
        self.assertEqual(observation(report,summary,lambda _: 'private')['consumedIncludedUsd'],0.036)

    def test_unknown_sku_still_stops_compute_observation(self):
        for product,sku in [('Actions','actions_future_runner'),('Git LFS','git_lfs_unknown')]:
            with self.subTest(sku=sku),self.assertRaisesRegex(ValueError,'Unclassified billing SKU'):
                eligible_sku(dict(product=product,sku=sku))

    def test_matching_gross_requires_matching_discount_and_net(self):
        row = dict(product='actions', sku='Actions Linux', grossAmount=0.036,
                   discountAmount=0.036, netAmount=0, repositoryName='private', date='2026-11-02')
        report = dict(source='local-fixture', account='jessicaKY', accountPlan='free', observedAt='2026-11-02T16:23:00+00:00', usageItems=[row])
        summary = dict(user='jessicaKY', timePeriod=dict(year=2026, month=11), usageItems=[row])
        def check(items):
            return observation(report, dict(summary, usageItems=items), lambda _: 'private')
        self.assertEqual(check([row])['consumedIncludedUsd'], 0.036)
        for changes in [dict(discountAmount=0.03), dict(netAmount=0.006)]:
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, 'not reconciled'):
                check([dict(row, **changes)])
