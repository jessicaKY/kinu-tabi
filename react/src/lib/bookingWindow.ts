import { useEffect, useState } from 'react'
import { apiConfigured, request } from './api'
export type BookingWindow={from:string;through:string;months:number;timezone:string}
export type AvailableSlot={id:string;label?:string;startTime?:string;available?:boolean}
export function availabilityMessage(status?:string){
 return ({NOT_OPEN:'此日期尚未開放預約，請選擇目前開放範圍內的日期。',NOT_SCHEDULED:'此日期的場次尚未排定，無法確認可預約名額。',CLOSED:'此日期休業或場次已關閉，請選擇其他日期。',ENDED:'此日期的受理時段已結束，請選擇其他日期。',PAST:'此日期已過期，請重新選擇日期。',FULL:'此日期目前沒有足以接待全員的名額，請選擇其他日期。'} as Record<string,string>)[status??'']??'暫時無法確認此日期的可預約場次，請稍後重試。'
}
export function useAvailability(path:string,enabled:boolean){
 const [version,setVersion]=useState(0)
 const [state,setState]=useState<{path:string;data:AvailableSlot[];status?:string;loading:boolean;error:string}>({path:'',data:[],loading:false,error:''})
 useEffect(()=>{
  const controller=new AbortController()
  if(!apiConfigured||!enabled)return
  setState({path,data:[],loading:true,error:''})
  request<{data:AvailableSlot[];meta?:{days?:{status:string}[]}}>(path,{signal:controller.signal}).then(value=>{
   if(!controller.signal.aborted)setState({path,data:value.data,status:value.meta?.days?.[0]?.status,loading:false,error:''})
  }).catch(err=>{if(!controller.signal.aborted)setState({path,data:[],loading:false,error:err.message})})
  return()=>controller.abort()
 },[path,enabled,version])
 return {...(enabled&&state.path===path?state:{data:[],status:undefined,loading:apiConfigured&&enabled,error:''}),reload:()=>setVersion(v=>v+1)}
}
