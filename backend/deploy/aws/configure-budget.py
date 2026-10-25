"""Run in CloudShell: US$8/10 alerts on tagged project cost before credits."""
import boto3
import json
account=boto3.client('sts').get_caller_identity()['Account']
ce=boto3.client('ce',region_name='us-east-1')
activation=ce.update_cost_allocation_tags_status(CostAllocationTagsStatus=[{'TagKey':'Project','Status':'Active'}])
if activation.get('Errors'):
    raise RuntimeError('Project billing tag not available yet; retry after AWS publishes the new tag. No working alert claimed.')
budgets=boto3.client('budgets',region_name='us-east-1')
name='KINU-TABI-test-credit-usage-10USD'
body={'BudgetName':name,'BudgetLimit':{'Amount':'10','Unit':'USD'},'TimeUnit':'MONTHLY','BudgetType':'COST','CostFilters':{'TagKeyValue':['user:Project$KINU-TABI']},'CostTypes':{'IncludeCredit':False,'IncludeRefund':False}}
notifications=[{'Notification':{'NotificationType':'ACTUAL','ComparisonOperator':'GREATER_THAN','Threshold':v,'ThresholdType':'PERCENTAGE'},'Subscribers':[{'SubscriptionType':'EMAIL','Address':'jessica.ky.lin@gmail.com'}]} for v in (80,100)]
try:
    budgets.describe_budget(AccountId=account,BudgetName=name)
except budgets.exceptions.NotFoundException:
    budgets.create_budget(AccountId=account,Budget=body,NotificationsWithSubscribers=notifications)
else:
    raise RuntimeError('Budget already exists; inspect rather than replacing its notification settings.')
verified=budgets.describe_budget(AccountId=account,BudgetName=name)['Budget']
assert verified['BudgetLimit']['Amount']=='10.0' or float(verified['BudgetLimit']['Amount'])==10
print(json.dumps({'budgetCreated':name,'alertUSD':[8,10],'creditConsumptionTracked':True,'hardCap':False,'billingDelayApplies':True}))
