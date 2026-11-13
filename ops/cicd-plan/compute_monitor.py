"""Check included compute immediately before an authorized Actions trigger."""
import argparse
import fcntl
import json
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from billing_readonly import ACCOUNT, api, capture, secure_load

STATE = Path(__file__).resolve().parents[2] / 'output/cicd-phase1-20261030/usage-monitor-state.json'
ALLOWANCE = Decimal('12')
THRESHOLD = Decimal('0.80')
RUNNERS = {'actions_linux', 'actions_linux_arm', 'actions_linux_slim',
           'actions_windows', 'actions_windows_arm', 'actions_macos'}
SANDBOX = {'sandbox_linux', 'sandbox_memory'}
# Summary uses product "Git LFS", while detail uses "git_lfs". Classify the
# documented storage/bandwidth SKUs explicitly; neither consumes compute credit.
EXCLUDED = {'actions_storage', 'actions_cache_storage', 'actions_custom_image_storage', 'sandbox_snapshot',
            'git_lfs_storage', 'git_lfs_bandwidth'}
OTHER_PRODUCTS = {'packages', 'codespaces', 'copilot', 'ghas', 'ghec', 'git_lfs', 'models', 'spark', 'code_quality'}


def amount(row, key):
    n = Decimal(str(row[key]))
    if not n.is_finite() or n < 0:
        raise ValueError('Invalid billing amount')
    return n


@lru_cache(maxsize=None)
def visibility(name):
    owner, sep, repo = name.partition('/')
    if not sep:
        owner, repo = ACCOUNT, name
    if owner.lower() != ACCOUNT.lower() or not re.fullmatch(r'[A-Za-z0-9_.-]+', repo) or repo in {'.', '..'}:
        raise ValueError('Unknown runner repository')
    result = subprocess.run(['gh', 'api', 'repos/' + owner + '/' + repo, '--jq', '.visibility'],
                            capture_output=True, text=True, timeout=25)
    if result.returncode or result.stdout.strip() not in {'public', 'internal', 'private'}:
        raise ValueError('Repository visibility unavailable')
    return result.stdout.strip()


def eligible_sku(row):
    sku = re.sub(r'[^a-z0-9]+', '_', row['sku'].lower()).strip('_')
    for label, canonical in [('linux', 'sandbox_linux'), ('memory', 'sandbox_memory'), ('snapshot', 'sandbox_snapshot')]:
        if sku == 'sandboxes_for_github_copilot_' + label:
            sku = canonical
    if sku in EXCLUDED or row['product'].lower() in OTHER_PRODUCTS:
        return None
    if sku in RUNNERS | SANDBOX:
        return sku
    raise ValueError('Unclassified billing SKU: ' + sku)


def add_billing_amounts(totals, sku, row):
    for field in ('grossAmount', 'discountAmount', 'netAmount'):
        key = (sku, field)
        totals[key] = totals.get(key, Decimal(0)) + amount(row, field)


def observation(report, summary, repo_visibility=visibility):
    observed = datetime.fromisoformat(report['observedAt'])
    cycle = observed.strftime('%Y-%m')
    if (report['account'].lower() != ACCOUNT.lower() or report['accountPlan'] != 'free'
        or summary['user'].lower() != ACCOUNT.lower()
        or summary['timePeriod']['year'] != observed.year or summary['timePeriod']['month'] != observed.month):
        raise ValueError('Billing account, Free plan or UTC month mismatch')
    totals = {}
    detail_totals = {}
    consumed = Decimal(0)
    for row in summary['usageItems']:
        sku = eligible_sku(row)
        if sku:
            add_billing_amounts(totals, sku, row)
    for row in report['usageItems']:
        if not row['date'].startswith(cycle + '-'):
            raise ValueError('Billing item outside requested month')
        sku = eligible_sku(row)
        if not sku:
            continue
        gross = amount(row, 'grossAmount')
        discount = amount(row, 'discountAmount')
        if discount > gross:
            raise ValueError('Unexpected discount')
        add_billing_amounts(detail_totals, sku, row)
        if sku in RUNNERS and repo_visibility(row['repositoryName']) == 'public':
            continue
        consumed += discount
    if set(totals) != set(detail_totals) or any(abs(v - detail_totals[k]) > Decimal('0.00001') for k,v in totals.items()):
        raise ValueError('Account summary and detail have not reconciled')
    if consumed > ALLOWANCE + Decimal('0.00001'):
        raise ValueError('Included discounts exceed Free allowance; check credit attribution')
    used = min(consumed, ALLOWANCE)
    next_year, next_month = (observed.year + 1, 1) if observed.month == 12 else (observed.year, observed.month + 1)
    return {'account': ACCOUNT, 'status': 'active', 'dataAccessVerified': True,
            'billingCycle': cycle, 'accountPlan': 'free', 'source': report['source'],
            'observedAt': report['observedAt'], 'includedAllowanceUsd': float(ALLOWANCE),
            'allowanceSource': 'GitHub authenticated Free plan; official monthly included compute table',
            'thresholdUsd': float(THRESHOLD * ALLOWANCE), 'consumedIncludedUsd': float(used),
            'usedRatio': float(used / ALLOWANCE), 'thresholdReached': used >= THRESHOLD * ALLOWANCE,
            'nextMeteredCycleUTC': datetime(next_year, next_month, 1, tzinfo=timezone.utc).isoformat(),
            'summaryVerified': True, 'knownBlocker': None, 'knownBlockerAlreadyReported': False}


def decision(state, current):
    if current['status'] == 'unknown':
        return 'quiet' if state.get('knownBlocker') == current['knownBlocker'] else 'source_error'
    if current['thresholdReached'] and state.get('lastNotifiedCycle') != current['billingCycle']:
        return 'threshold'
    return 'recovered' if state.get('status') != 'active' else 'quiet'


def poll(state_path=STATE):
    with state_path.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(state_path.read_text())
        try:
            token = secure_load()
            report = capture(token)
            path = report['source'].replace('/usage?', '/usage/summary?')
            current = observation(report, api(path, token))
        except (RuntimeError, OSError, ValueError, KeyError, TypeError, ArithmeticError, subprocess.TimeoutExpired) as err:
            current = {'status': 'unknown', 'observedAt': datetime.now(timezone.utc).isoformat(),
                       'usedRatio': None, 'consumedIncludedUsd': None, 'thresholdReached': None,
                       'summaryVerified': False, 'dataAccessVerified': False,
                       'knownBlocker': str(err), 'knownBlockerAlreadyReported': True}
        action = decision(state, current)
        state.update(current)
        state.pop('exampleOnly', None)
        if action == 'threshold':
            state['lastNotifiedCycle'] = current['billingCycle']
        with tempfile.NamedTemporaryFile('w', dir=state_path.parent, delete=False) as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
        os.replace(handle.name, state_path)
        return dict(current, decision=action)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before-actions', required=True, action='store_true',
                        help='A push, PR event or dispatch is about to start GitHub Actions')
    parser.parse_args()
    result = poll()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result['status'] == 'active' else 1)
