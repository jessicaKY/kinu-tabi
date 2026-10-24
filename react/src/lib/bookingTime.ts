// Render scheduled visits in Japan time, independent of the viewer's timezone.
export function formatBookingTime(value?:string,timeLabel='預約時間') {
 if(!value||!/^\d{4}-\d{2}-\d{2}T/.test(value))return value??''
 const date=new Date(/(?:Z|[+-]\d{2}:?\d{2})$/.test(value)?value:value+'+09:00')
 if(Number.isNaN(date.getTime()))return value
 const parts=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Tokyo',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(date)
 const part=(type:string)=>parts.find(p=>p.type===type)?.value??''
 return `${part('year')}-${part('month')}-${part('day')}　${timeLabel?timeLabel+' ':''}${part('hour')}:${part('minute')}`
}
