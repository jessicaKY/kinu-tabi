import {describe,it,expect} from 'vitest'
import {nextInventoryDay,japanDay,stockAlertTitle,blockedDescription,type StockAlert} from './inventoryAlerts'
const now=new Date('2026-10-26T14:59:59Z')
const a:StockAlert={kind:'KIMONO',resourceId:'x',name:'暖橘花卉和服',baseline:1,physicalCount:1,serviceable:0,confirmedDemand:1,pendingDemand:0,shortage:1,holdShortage:1,missing:0,blocked:[{inventoryId:'u',status:'RENTED'}],affectedBookings:['KB1'],bookingNos:['KB1']}
describe('inventory alert wording',()=>{
 it('uses Japan midnight across month/year',()=>{expect(japanDay(1,now)).toBe('2026-10-27');expect(japanDay(0,new Date('2026-10-26T15:00:00Z'))).toBe('2026-10-27');expect(japanDay(1,new Date('2026-12-31T01:00:00Z'))).toBe('2027-01-01')})
 it('states real shortage and tomorrow',()=>expect(stockAlertTitle(a,'2026-10-27',now)).toBe('明日庫存不足：暖橘花卉和服缺 1 件'))
 it('distinguishes pending holds from confirmed promises',()=>expect(stockAlertTitle({...a,shortage:0},'2026-10-27',now)).toContain('保留需求'))
 it('does not call an unavailable assignment a shortage when spare units exist',()=>expect(stockAlertTitle({...a,shortage:0,holdShortage:0},'2026-10-27',now)).toContain('預約分配需調整'))
 it('explains physical reasons instead of generic maintenance',()=>expect(blockedDescription(a)).toBe('尚未歸還 1 件'))
})

describe('selected inventory date determines the following service day',()=>{
 it('uses the selected day rather than today',()=>expect(nextInventoryDay('2026-11-20')).toBe('2026-11-21'))
 it('crosses month and year boundaries',()=>{expect(nextInventoryDay('2026-11-30')).toBe('2026-12-01');expect(nextInventoryDay('2026-12-31')).toBe('2027-01-01')})
 it('handles leap years and ordinary February',()=>{expect(nextInventoryDay('2028-02-28')).toBe('2028-02-29');expect(nextInventoryDay('2028-02-29')).toBe('2028-03-01');expect(nextInventoryDay('2027-02-28')).toBe('2027-03-01')})
 it('rejects invalid dates instead of silently shifting them',()=>{expect(nextInventoryDay('')).toBe('');expect(nextInventoryDay('2026-02-30')).toBe('')})
})
