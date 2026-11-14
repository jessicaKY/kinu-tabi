export type StockAlert = {kind:'KIMONO'|'BELT';resourceId:string;name:string;baseline:number;physicalCount:number;serviceable:number;confirmedDemand:number;pendingDemand:number;shortage:number;holdShortage:number;missing:number;blocked:{inventoryId:string;status:string}[];affectedBookings:string[];bookingNos:string[];bookings?:{bookingNo:string;name:string;startTime?:string;date:string;assignedUnavailable:boolean}[]}
export const handlingLabels={PHYSICAL_CHECKED:'已核對實物',REPLACEMENT_ARRANGED:'已安排替代',CUSTOMER_CONTACTED:'已聯絡客人'} as const
export function japanDay(offset=0, now=new Date()) {
 const day=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Tokyo'}).format(now)
 return new Date(Date.parse(day+'T00:00:00Z')+offset*86400000).toISOString().slice(0,10)
}
export function stockAlertTitle(a:StockAlert, day:string, now=new Date()) {
 const when=day===japanDay(1,now)?'明日':day===japanDay(0,now)?'今日':day+' '
 return a.shortage>0?`${when}庫存不足：${a.name}缺 ${a.shortage} 件`:a.holdShortage>0?`${when}保留需求超出可用庫存：${a.name}`:a.affectedBookings.length?`${when}預約分配需調整：${a.name}`:`庫存狀態待核對：${a.name}`
}
export function blockedDescription(a:StockAlert) {
 const labels:Record<string,string>={RENTED:'尚未歸還',CLEANING:'尚未完成清潔',MAINTENANCE:'維修中',INACTIVE:'停用／遺失'}
 const counts=new Map<string,number>()
 for(const u of a.blocked)counts.set(labels[u.status]??'狀態待確認',(counts.get(labels[u.status]??'狀態待確認')??0)+1)
 if(a.missing)counts.set('缺少實體登記',a.missing)
 if(a.physicalCount>a.baseline)counts.set('超出基準登記',a.physicalCount-a.baseline)
 return [...counts].map(([label,count])=>`${label} ${count} 件`).join('、')||'請核對商品與預約分配'
}

// Civil calendar arithmetic, independent of the computer's local timezone.
export function nextInventoryDay(day:string) {
 const date=new Date(day+'T00:00:00Z')
 if(!/^\d{4}-\d{2}-\d{2}$/.test(day)||!Number.isFinite(date.getTime())||date.toISOString().slice(0,10)!==day)return ''
 date.setUTCDate(date.getUTCDate()+1)
 return date.toISOString().slice(0,10)
}
