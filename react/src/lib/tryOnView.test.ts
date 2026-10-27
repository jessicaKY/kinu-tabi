import { describe, expect, it } from 'vitest'
import { readTryOnView, saveTryOnView } from './tryOnView'
import { tryOnGallery } from './tryOnGallery'
import type { Participant, Job } from './domain'
const person: Participant = { id:'female_1', role:'FEMALE', kimonoId:'f2', beltId:'blue' }
function memory() { const data=new Map<string,string>(); return { data, getItem:(k:string)=>data.get(k)??null, setItem:(k:string,v:string)=>{data.set(k,v)} } }
const scene:Job={jobId:'scene',sessionId:'session',planId:'plan',participantId:'female_1',kimonoId:'f2',beltId:'blue',kind:'SCENE',status:'SUCCEEDED',imageUrl:'/fresh-signed-image',editReference:{parentJobId:'base',sceneId:'shrine'}}
describe('return to the existing try-on view',()=>{
 it('restores a completed scene from fresh member history without an upload or live job',()=>{
  const storage=memory(); saveTryOnView(storage,'member','plan',person,{sessionId:'session',sceneId:'shrine'})
  const restored=readTryOnView(storage,'member','plan',person)!
  const gallery=tryOnGallery([scene],undefined,'plan',person,restored.sessionId)
  expect(gallery.scenes.get(restored.sceneId)?.imageUrl).toBe('/fresh-signed-image')
  expect([...storage.data.values()][0]).toBe('{"sessionId":"session","sceneId":"shrine"}')
 })
 it('keeps original-image selection rather than restoring an older scene',()=>{
  const storage=memory(); saveTryOnView(storage,'a','plan',person,{sessionId:'s',sceneId:'shrine'});saveTryOnView(storage,'a','plan',person,{sessionId:'s',sceneId:''})
  expect(readTryOnView(storage,'a','plan',person)?.sceneId).toBe('')
 })
 it('isolates accounts, plans, travellers, kimonos and belts',()=>{
  const storage=memory();saveTryOnView(storage,'a','plan',person,{sessionId:'s',sceneId:'shrine'})
  expect(readTryOnView(storage,'b','plan',person)).toBeUndefined()
  expect(readTryOnView(storage,'a','other',person)).toBeUndefined()
  for(const change of [{id:'male_1'},{kimonoId:'f3'},{beltId:'pink'},{role:'MALE' as const}])expect(readTryOnView(storage,'a','plan',{...person,...change})).toBeUndefined()
 })
 it('never restores an expired or deleted result just because a view was saved',()=>{
  expect(tryOnGallery([{...scene,imageUrl:undefined}],undefined,'plan',person,'session').scenes.size).toBe(0)
  expect(tryOnGallery([],undefined,'plan',person,'session').scenes.size).toBe(0)
 })
 it('fails safely for disabled storage or invalid data',()=>{
  expect(readTryOnView({getItem:()=>'{broken'},'a','plan',person)).toBeUndefined()
  expect(()=>saveTryOnView({setItem:()=>{throw Error('disabled')}},'a','plan',person,{sessionId:'s',sceneId:''})).not.toThrow()
  const storage=memory();saveTryOnView(storage,'','plan',person,{sessionId:'s',sceneId:''});expect(storage.data.size).toBe(0)
 })
})
