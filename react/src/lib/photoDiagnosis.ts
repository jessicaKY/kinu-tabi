import { FilesetResolver, ObjectDetector, PoseLandmarker, type NormalizedLandmark } from '@mediapipe/tasks-vision'

export type PhotoDiagnosis = { status: 'clear' | 'advice' | 'unavailable'; people: string; pose: string; completeness: string }
// These are product heuristics, not Vertex AI acceptance criteria. Low confidence
// means unknown; landmarks cannot establish identity, age or safety eligibility.
export function assessPhoto(personCount: number, poses: NormalizedLandmark[][]): PhotoDiagnosis {
  const multiple = personCount > 1 || poses.length > 1
  const found = personCount > 0 || poses.length > 0
  const points = poses.length === 1 ? poses[0] : []
  const visible = (i: number) => { const p = points[i]; return !!p && Number.isFinite(p.x) && Number.isFinite(p.y) && p.visibility >= .6 && p.x > .02 && p.x < .98 && p.y > .02 && p.y < .98 }
  const torso = [11, 12, 23, 24].every(visible)
  const complete = [0, 11, 12, 23, 24, 25, 26, 27, 28, 31, 32].every(visible)
  const upright = torso && (points[23].y + points[24].y - points[11].y - points[12].y) / 2 > .12
    && Math.abs(points[11].y - points[12].y) < Math.abs(points[11].x - points[12].x) * .5
  return {
    status: !multiple && found && complete && upright ? 'clear' : 'advice',
    people: multiple ? 'multiple' : found ? 'single' : 'unknown',
    pose: multiple || !torso ? 'unknown' : upright ? 'upright' : 'adjust',
    completeness: multiple || !points.length ? 'unknown' : complete ? 'complete' : 'partial',
  }
}
export const unavailableDiagnosis: PhotoDiagnosis = { status: 'unavailable', people: 'unknown', pose: 'unknown', completeness: 'unknown' }
const copy: Record<string, [string, string]> = {
  single: ['偵測到一位人物（可能漏判背景人物）。', 'One person detected; background people may be missed.'],
  multiple: ['疑似多人，建議改用單人照片。', 'Multiple people may be present. Use a single-person photo.'],
  unknown: ['無法確認，請自行檢查照片。', 'Unable to confirm. Please check the photo.'],
  upright: ['軀幹關鍵點大致直立；請另確認正面朝向鏡頭。', 'Torso appears upright; also check that you face the camera.'],
  adjust: ['姿態可能傾斜或不適合，建議正面自然站立。', 'Pose may be tilted or unsuitable. Try standing naturally facing the camera.'],
  complete: ['頭部至腳部主要關鍵點可見。', 'Main landmarks from head to feet are visible.'],
  partial: ['部分身體關鍵點無法確認，可能裁切或遮擋；建議全身入鏡。', 'Some landmarks are unclear, possibly cropped or covered. Try a full-body photo.'],
}
export function diagnosisLines(result: PhotoDiagnosis, english = false): string[] {
  const pick = (zh: string, en: string) => english ? en : zh
  if (result.status === 'unavailable') return [pick('診斷失敗：照片格式已通過；人物與姿態診斷暫時無法完成，可重新診斷或自行檢查。', 'Diagnosis failed: format passed, but person and pose diagnosis is unavailable. Retry or check the photo yourself.')]
  return [pick(result.status === 'clear' ? '照片診斷：未發現明顯構圖問題，可嘗試 AI 試穿。' : '照片診斷：建議調整照片，請檢查以下項目。', result.status === 'clear' ? 'Photo diagnosis: no obvious framing issues found. You can try AI try-on.' : 'Photo diagnosis: consider adjusting the photo. Review the following items.'),
    ...(['people', 'pose', 'completeness'] as const).map((key, i) => `${pick(['人物', '姿態', '完整度'][i], ['Person', 'Pose', 'Completeness'][i])}：${copy[result[key]][english ? 1 : 0]}`)]
}

// The existing AWS signed photo URL is displayed by <img> without CORS, but
// reading its pixels uses the existing same-origin /api reverse proxy.
export function diagnosisPhotoUrl(value: string, origin = location.origin): string {
  const url = new URL(value, origin)
  if (url.origin === origin) return url.href
  if (url.origin === 'https://43.213.13.28' && /^\/api\/try-on\/media\/photo\/[A-Za-z0-9_-]+$/.test(url.pathname)) return url.pathname + url.search
  throw new Error('Unsupported photo origin')
}

// Serialize SDK setup: both tasks share the WASM loader. Never send photos to a
// model service. Only same-site model/runtime files and the existing photo GET.
let queue: Promise<unknown> = Promise.resolve()
export function diagnosePhoto(photoUrl: string, signal: AbortSignal): Promise<PhotoDiagnosis> {
  const task = queue.catch(() => {}).then(async () => {
    let detector: ObjectDetector | undefined; let pose: PoseLandmarker | undefined
    let bitmap: ImageBitmap | undefined
    try {
      signal.throwIfAborted()
      const response = await fetch(diagnosisPhotoUrl(photoUrl), { signal })
      if (!response.ok) throw new Error('Photo unavailable')
      bitmap = await createImageBitmap(await response.blob())
      const scale = Math.min(1, 1280 / Math.max(bitmap.width, bitmap.height))
      const canvas = document.createElement('canvas')
      canvas.width = Math.round(bitmap.width * scale); canvas.height = Math.round(bitmap.height * scale)
      const context = canvas.getContext('2d'); if (!context) throw new Error('Canvas unavailable')
      context.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
      const root = '/mediapipe/v0.10.32'
      const files = await FilesetResolver.forVisionTasks(root + '/wasm')
      signal.throwIfAborted()
      detector = await ObjectDetector.createFromOptions(files, { baseOptions: { modelAssetPath: root + '/person.tflite', delegate: 'CPU' }, runningMode: 'IMAGE', categoryAllowlist: ['person'], scoreThreshold: .45, maxResults: 5 })
      // Let the browser paint the progress message before synchronous inference.
      await new Promise(resolve => setTimeout(resolve, 0)); signal.throwIfAborted()
      const people = detector.detect(canvas).detections.length
      detector.close(); detector = undefined
      pose = await PoseLandmarker.createFromOptions(files, { baseOptions: { modelAssetPath: root + '/pose.task', delegate: 'CPU' }, runningMode: 'IMAGE', numPoses: 2, minPoseDetectionConfidence: .5, minPosePresenceConfidence: .5 })
      await new Promise(resolve => setTimeout(resolve, 0)); signal.throwIfAborted()
      const result = assessPhoto(people, pose.detect(canvas).landmarks)
      signal.throwIfAborted()
      return result
    } finally { detector?.close(); pose?.close(); bitmap?.close() }
  })
  queue = task
  return task
}
