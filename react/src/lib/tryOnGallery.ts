import { isJobDone, type Job, type Participant } from './domain'

export function tryOnGallery(history: Job[], live: Job | undefined, planId: string, person: Participant, activeSessionId?: string) {
  const matching = history.filter(job => job.planId === planId && job.participantId === person.id)
  const outfit = (job: Job) => job.kimonoId === person.kimonoId
    && (person.role === 'MALE' || (job.beltId ?? null) === (person.beltId ?? null))
  const completed = (job: Job) => isJobDone(job.status) && !!(job.imageUrl || job.resultUrl)
  const lastBase = matching.find(job => outfit(job) && completed(job) && job.kind !== 'SCENE')
  const lastScene = matching.find(job => outfit(job) && completed(job) && job.kind === 'SCENE')
  const sessionId = activeSessionId ?? live?.sessionId ?? lastBase?.sessionId ?? lastScene?.sessionId
  // Refreshed history renews signed image URLs; a completed local job may have
  // retained an expired URL. Pending live jobs still take precedence.
  const freshLive = live && completed(live) ? matching.find(job => job.jobId === live.jobId) ?? live : live
  const jobs = [freshLive, ...matching].filter((job): job is Job => !!job && !!sessionId && job.sessionId === sessionId && outfit(job))
    .filter((job, index, all) => all.findIndex(other => other.jobId === job.jobId) === index)
  const base = jobs.find(job => completed(job) && job.kind !== 'SCENE')
  const scenes = new Map<string, Job>()
  for (const job of jobs) {
    const sceneId = job.kind === 'SCENE' ? job.editReference?.sceneId : undefined
    if (sceneId && completed(job) && !scenes.has(sceneId)) scenes.set(sceneId, job)
  }
  return { base, scenes, latest: jobs[0], sessionId }
}
