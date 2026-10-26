"""Inspect/enable only the services required for the Try-On experiment.

Uses server-side ADC. Never prints credentials or full provider error bodies.
"""
import argparse
import json
import time

import google.auth
from google.auth.transport.requests import AuthorizedSession


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--project', required=True)
    parser.add_argument('--enable-api', action='store_true')
    parser.add_argument('--budget-twd', type=int)
    args = parser.parse_args()
    credentials, _ = google.auth.default(scopes=['https://www.googleapis.com/auth/cloud-platform'])
    session = AuthorizedSession(credentials)

    def request(method, url, **kw):
        result = session.request(method, url, timeout=45, **kw)
        if not result.ok:
            error = result.json().get('error', {})
            print(json.dumps({'httpStatus': result.status_code, 'status': error.get('status'),
                              'message': error.get('message'),
                              'reason': [d.get('reason') for d in error.get('details', [])
                                         if isinstance(d, dict) and d.get('reason')]}, ensure_ascii=False))
            raise SystemExit(1)
        return result.json()

    def ensure_service(project_ref, service):
        url = f'https://serviceusage.googleapis.com/v1/projects/{project_ref}/services/{service}'
        state = request('GET', url).get('state')
        if state != 'ENABLED' and args.enable_api:
            operation = request('POST', url + ':enable', json={})
            for _ in range(30):
                if operation.get('done'):
                    break
                time.sleep(1)
                operation = request('GET', 'https://serviceusage.googleapis.com/v1/' + operation['name'])
            if not operation.get('done') or operation.get('error'):
                print(json.dumps({'service': service, 'enableStatus': 'PENDING_OR_FAILED'}))
                raise SystemExit(1)
            state = request('GET', url).get('state')
        print(json.dumps({'service': service, 'state': state}))

    for service in ['cloudresourcemanager.googleapis.com', 'cloudbilling.googleapis.com']:
        ensure_service(args.project, service)
    project = request('GET', f'https://cloudresourcemanager.googleapis.com/v1/projects/{args.project}')
    number = project['projectNumber']
    print(json.dumps({'projectId': project['projectId'], 'projectNumber': number,
                      'displayName': project.get('name')}))
    billing = request('GET', f'https://cloudbilling.googleapis.com/v1/projects/{args.project}/billingInfo')
    print(json.dumps({'billingEnabled': billing.get('billingEnabled')}))
    services = ['aiplatform.googleapis.com']
    if args.budget_twd:
        services.append('billingbudgets.googleapis.com')
    for service in services:
        ensure_service(number, service)
    if args.budget_twd:
        if not 1 <= args.budget_twd <= 1000:
            raise SystemExit('本次提醒上限為TWD1000。')
        url = 'https://billingbudgets.googleapis.com/v1/' + billing['billingAccountName'] + '/budgets'
        name = 'KINU TABI Try-On monthly usage'
        budgets = request('GET', url).get('budgets', [])
        existing = next((b for b in budgets if b.get('displayName') == name), None)
        if existing:
            print(json.dumps({'budget': existing.get('displayName'), 'amount': existing.get('amount'),
                              'status': 'EXISTS_NOT_MODIFIED'}))
        else:
            budget = request('POST', url, json={
                'displayName': name,
                'budgetFilter': {'projects': [f'projects/{number}'], 'calendarPeriod': 'MONTH',
                                 'creditTypesTreatment': 'EXCLUDE_ALL_CREDITS'},
                'amount': {'specifiedAmount': {'currencyCode': 'TWD', 'units': str(args.budget_twd)}},
                'thresholdRules': [{'thresholdPercent': value, 'spendBasis': 'CURRENT_SPEND'}
                                   for value in (0.5, 0.8, 1.0)],
                'notificationsRule': {'disableDefaultIamRecipients': False,
                                      'enableProjectLevelRecipients': True},
            })
            print(json.dumps({'budget': budget['displayName'], 'amount': budget['amount'], 'status': 'CREATED'}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
