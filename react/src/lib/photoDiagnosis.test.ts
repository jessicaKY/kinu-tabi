import { afterEach, describe, expect, it, vi } from 'vitest'
import { assessPhoto, diagnosePhoto, diagnosisLines, unavailableDiagnosis } from './photoDiagnosis'
import { FilesetResolver } from '@mediapipe/tasks-vision'
import type { NormalizedLandmark } from '@mediapipe/tasks-vision'
function standing(): NormalizedLandmark[] {
  const p=Array.from({length:33},()=>({x:.5,y:.5,z:0,visibility:.99}))
  p[0]={...p[0],y:.08}
  for(const [a,b,y] of [[11,12,.25],[23,24,.5],[25,26,.7],[27,28,.88],[31,32,.93]]){p[a]={...p[a],x:.4,y};p[b]={...p[b],x:.6,y}}
  return p
}
describe('photo diagnosis advice, never provider certification',()=>{
  it('identifies a fully visible upright subject',()=>expect(assessPhoto(1,[standing()])).toEqual({status:'clear',people:'single',pose:'upright',completeness:'complete'}))
  it('does not certify a photo with no person or pose',()=>expect(assessPhoto(0,[])).toEqual({status:'advice',people:'unknown',pose:'unknown',completeness:'unknown'}))
  it('warns on multiple people from either detector',()=>{for(const [n,poses] of [[2,[standing()]],[0,[standing(),standing()]]] as const)expect(assessPhoto(n,[...poses]).people).toBe('multiple')})
  it('does not confuse detector-only results with a complete body',()=>expect(assessPhoto(1,[]).completeness).toBe('unknown'))
  it('treats missing, outside and uncertain feet as possible cropping/occlusion',()=>{
    for(const foot of [{x:.5,y:1.1,visibility:.99},{x:.5,y:.9,visibility:.2},{x:NaN,y:.9,visibility:.99}]){const p=standing();p[31]={...foot,z:0};expect(assessPhoto(1,[p]).completeness).toBe('partial');expect(assessPhoto(1,[p]).status).toBe('advice')}
  })
  it('warns on a tilted torso while leaving completeness independent',()=>{const p=standing();p[12].y=.4;expect(assessPhoto(1,[p]).pose).toBe('adjust')})
  it('reports unavailable rather than a pass, with both languages',()=>{expect(diagnosisLines(unavailableDiagnosis)[0]).toContain('暫時無法完成');expect(diagnosisLines(unavailableDiagnosis,true)[0]).toContain('unavailable')})
})

 describe('diagnosis failures and cancellation',()=>{
  afterEach(()=>{vi.restoreAllMocks();vi.unstubAllGlobals()})
  it('aborts before fetching a photo or model',async()=>{
    const fetch=vi.fn();vi.stubGlobal('fetch',fetch);const controller=new AbortController();controller.abort();
    await expect(diagnosePhoto('/photo',controller.signal)).rejects.toThrow();expect(fetch).not.toHaveBeenCalled()
  })
  it('rejects an inaccessible photo without a generation request',async()=>{
    const fetch=vi.fn().mockResolvedValue({ok:false});vi.stubGlobal('fetch',fetch);
    await expect(diagnosePhoto('/photo',new AbortController().signal)).rejects.toThrow('Photo unavailable');expect(fetch).toHaveBeenCalledTimes(1);expect(fetch.mock.calls[0][0]).toBe('/photo')
  })
  it('surfaces model failure and releases decoded photo pixels',async()=>{
    const close=vi.fn();vi.stubGlobal('fetch',vi.fn().mockResolvedValue({ok:true,blob:async()=>new Blob()}));
    vi.stubGlobal('createImageBitmap',async()=>({width:640,height:800,close}));
    vi.stubGlobal('document',{createElement:()=>({getContext:()=>({drawImage:vi.fn()})})});
    vi.spyOn(FilesetResolver,'forVisionTasks').mockRejectedValue(new Error('Model network unavailable'));
    await expect(diagnosePhoto('/photo',new AbortController().signal)).rejects.toThrow('Model network unavailable');expect(close).toHaveBeenCalledOnce()
  })
})
