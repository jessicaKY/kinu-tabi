# Sandbox expired hold release

Operator-only, sandbox-only release after a unique matched provider Record and Trade History check, expired hold and 20-minute delay. Shared owner/day and row locks atomically commit a separate cancellation marker with stock release. Payment truth is retained. Late results are quarantined: no booking, stock reacquisition, refund dispatch or mail. No public operator endpoint or schema migration.

Both API and payment-reconcile must run the marker-aware version before the operator CLI may be used. Rollback to marker-unaware images is prohibited after the first release. Before release, ordinary reviewed rollback remains available. Preserve a marker-aware fix for later recovery.

API and payment worker have distinct original baselines; worker source retains its existing projection/dependency behavior. PostgreSQL tests passed 7 cases on each actual baseline, including concurrent release, reconciliation in flight, provider identity and hidden authorization/capture/refund checks. Local Docker 29 loaded and exported the exact config digest and layers; no-network/no-private-environment imports passed. Remote Docker 25 uses config digest IDs. Host AppleDouble metadata was removed from all affected API history layers; other file bytes and runtime config remain unchanged.

Only immutable reviewed images may be preloaded using preload.py under the existing shared GitHub lock. Preloading does not restart services or change IAM. Formal execution remains in the existing KINU AWS service release workflow with final human confirmation. Worker deploy precedes API; hold cancellation follows verified completion of both.

All customer/order/provider identifiers and live check results stay in private operations evidence and are excluded from this source. No credentials are included.
