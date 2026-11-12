"""Read-only aggregate queries and fence/DB observation normalization.

Caller provides a read-only DB transaction and protected runtime fence. Queries
return counts only, never member/order identifiers or content. No DB credentials,
connections, writes, retry or provider calls are implemented here.
"""
from common import need, digest, exact, fresh, sha

QUERIES = {
    'try-on-worker': {'try_on': "SELECT COUNT(*) FROM ai_try_on.jobs WHERE status IN ('PROCESSING','UNKNOWN')"},
    'payment-reconcile': {
        'payments': "SELECT COUNT(*) FROM payment_orders WHERE payment_status IN ('PAYMENT_PENDING','REVIEW_REQUIRED','REFUND_REQUIRED')",
        'refunds': "SELECT COUNT(*) FROM refunds WHERE status IN ('PROCESSING','REVIEW_REQUIRED')"},
    'lifecycle-worker': {'mail': "SELECT COUNT(*) FROM notification_jobs WHERE status IN ('SENDING','REVIEW_REQUIRED')"},
    'hold-expiry': {},
}


def collect(fence, ticket, query_scalar, now, transaction_readonly, producer_fence):
    """Intake fence + all unknown outcomes must be clear; samples alone are not locks.

The caller must hold the approved producer fence throughout this check AND update.
For a single worker, queued work may remain: claims are paused and resume later.
For a multi-service/API update, producer_fence must cover all affected producers.
"""
    first = fence.snapshot(ticket)
    need(transaction_readonly is True, '只接受唯讀資料庫交易')
    need(query_scalar('SELECT version_num FROM alembic_version') == '0019_image_edits', '資料庫schema不符')
    exact(producer_fence, 'ticket checkedAt heldUntilAcceptance reportSha256')
    fresh(producer_fence['checkedAt'], now, 60)
    need(producer_fence['ticket'] == ticket and producer_fence['heldUntilAcceptance'] is True and
         sha(producer_fence['reportSha256']), '來源端尚未停止接新工作')
    counts = {}
    for key, sql in QUERIES[first['service']].items():
        value = query_scalar(sql)
        need(type(value) is int and value >= 0, '資料庫工作數量未知')
        counts[key] = value
    second = fence.snapshot(ticket)
    need(first == second and second['activeWork'] == 0, '排空期間狀態改變或仍有工作')
    uncertain = second['uncertainWork'] + sum(counts.values())
    need(uncertain == 0, '仍有未釐清的付款、生成或寄信結果；不能重送或部署')
    return {'ticket': ticket, 'service': second['service'], 'imageId': second['imageId'], 'checkedAt': now,
            'producerFenceEvidence': producer_fence['reportSha256'], 'activeWork': 0, 'uncertainWork': 0,
            'noNewClaims': True, 'fenceHeldUntilAcceptance': True, 'resumeRequiresAcceptance': True}, {
                'aggregateCounts': counts, 'queriesSha256': digest(QUERIES[first['service']]),
                'databaseWrites': False, 'providerCalls': False}
