export function photoFileError(file:{size:number;type:string;name:string}){
 if(file.size===0)return '照片檔案是空的，請重新選擇。'
 if(file.size>10*1024*1024)return '照片上限為 10 MB。'
 if(!['image/jpeg','image/png','image/heic','image/heif'].includes(file.type)&&! /\.hei[cf]$/i.test(file.name))return '請選 JPEG、PNG 或 HEIC 照片。'
 return ''
}
