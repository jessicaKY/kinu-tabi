import { useTranslation } from '../lib/i18n'
export function TryOnPhotoGuidance(){
  const t = useTranslation()
return <div className="mt-4 text-xs leading-6 text-muted"><p className="font-medium text-ink">{t("照片建議")}</p><p>{t("單人正面站立、頭到腳完整入鏡，雙手自然放下、雙腳清楚可見；光線充足、背景簡單，避免遮擋身體或穿著過於寬鬆的衣物。")}</p><p className="mt-1 text-[11px]">{t("JPEG / PNG / HEIC · 10 MB 以內 · 至少 256 × 256px。HEIC 上傳後轉為 JPEG；格式檢查不代表姿勢或生成品質保證。上傳與檢查不扣生成次數。")}</p></div>}
export const tryOnLimitNotice='AI 可能調整手勢、腳部與鞋子等細節，照片符合建議仍無法保證完全保留原貌。'

export const aiImageNotice=(kind?:string)=>kind==='SCENE'||kind==='BELT'?'此圖片由 Google AI 編輯，僅供穿搭參考，與實際穿著或現場效果可能有差異。':'此圖片由 Google Virtual Try-On 生成，僅供穿搭參考，與實際穿著效果可能有差異。'
