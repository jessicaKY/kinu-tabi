"""Build the documented current UI from reviewed page definitions; no service calls."""
import copy, json, re, shutil
from pathlib import Path

ROOT = Path(__file__).parent
archive = ROOT / 'history/index-20261016.html'
archive.parent.mkdir(exist_ok=True)
if not archive.exists():
    shutil.copyfile(ROOT / 'index.html', archive)
base = archive.read_text()
old = json.loads(re.search(r'id="wf-data">(.*?)</script>', base, re.S)[1])
pages = []
def action(label, target='', effect='僅展示操作位置，不呼叫正式服務'):
    return dict(label=label,target=target,effect=effect)
def block(title, lines, position='main', kind='content', actions=(), controls=()):
    return dict(title=title,lines=lines.split('|') if isinstance(lines,str) else lines,position=position,kind=kind,actions=list(actions),controls=list(controls))
def field(label, type='select', options=None):
    return dict(label=label,type=type,options=options or [])
def page(id, name, route, group, blocks, *, layout='stack', access='公開', source='', rules=(), actor='', step=None):
    p=dict(id=id,name=name,route=route,group=group,blocks=blocks,layout=layout,access=access,
        source=source,phase='2026-11-28',rules=list(rules),api=[],actor=actor,step=step,
        goal='依現行頁面整理的低擬真線框；按鈕只切換文件畫面，不送出資料。')
    pages.append(p)
    return p
public='公開探索'; member='會員中心'; trial='試穿與收藏'; booking='預約與付款'; admin='門市後台'
plans=['經典和服方案','情侶和服方案','和服外拍方案']
roles=['女生和服','男生和服']
garments=['白底紅花和服','白底紫玫瑰和服','暖橘花卉和服']
belts=['基本腰帶（不加購）','淡藍紫粉飾腰帶(含帶留)','粉灰紫織紋腰帶(含帶留)','金韻白花腰帶(含帶留)']
scenes=['原始和服試穿圖','櫻花小徑','寺院庭園']
outfit_controls=[field('和服角色',options=roles),field('和服（統一尺寸）',options=garments),field('腰帶（女生選用）',options=belts)]
outfit_rules=['所有和服統一尺寸；女生僅可選腰帶，男生無可選配件。','預製穿搭圖與本人生成結果分開標示。']

page('home','首頁','/',public,[
 block('KINU TABI 品牌主視覺','穿上一段屬於你的日本旅程|東京・京都和服租借／AI 造型預覽／門市預約','hero','image',[action('探索和服方案','plans'),action('AI 預覽我的造型','tryon')]),
 block('不知道怎麼選？從你的旅程開始','依三項條件推薦方案',controls=[field('旅遊城市',options=['東京・淺草','京都・祇園']),field('同行對象',options=['一個人','情侶','朋友／家人']),field('使用目的',options=['觀光／城市散策','旅拍／紀念攝影','主題派對／聚會','七五三參拜','婚禮出席／正式儀式','茶道／藝文體驗','兩家人會面'])],actions=[action('查看推薦方案','plans')]),
 block('第一次穿和服，也可以很從容','① 選擇方案 → ② 預約付款 → ③ 到店體驗|AI 與收藏皆為選用'),
 block('先遇見，適合你的和服造型','照片與預製風格圖位置|登入與確認後才生成；情侶照片分人管理',kind='image',actions=[action('開始 AI 和服試穿','tryon'),action('直接預約','booking-store')]),
 block('和服風格靈感','京都午後散策／東京情侶體驗／京都清新造型|風格參考圖片，不是旅客實拍紀錄',kind='cards',actions=[action('查看相近方案','plans')]),
 block('出發前，你可能想知道','AI 選用、統一尺寸、配件、情侶照片、人數與取消等問題',actions=[action('查看全部常見問題','faq')]),
 block('準備好穿上你的日本旅程了嗎？','品牌收尾與行動入口','bottom',actions=[action('開始規劃體驗','booking-store'),action('再看看方案','plans')])],source='Home.tsx；正式站 /')
page('plans','探索和服方案','/plans',public,[
 block('篩選與搜尋','城市、同行對象、關鍵字；可清除條件','hero',controls=[field('旅遊城市',options=['所有城市','東京・淺草','京都・祇園']),field('同行對象',options=['所有方案','個人／親友','情侶（兩人）']),field('搜尋方案','text'),field('方案排序',options=['預設排序','價格由低至高','價格由高至低'])]),
 block('三個方案','經典和服／情侶和服／和服外拍|方案圖、適用門市、TWD 含稅示範價',kind='cards',actions=[action('查看方案詳情','detail')]),
 block('比較入口','和服比較從本人收藏選 2～3 個造型；外拍比較可公開瀏覽','bottom',actions=[action('查看外拍比較','photo-compare'),action('我的造型收藏','looks')])],source='Plans.tsx；正式站 /plans',rules=outfit_rules)
page('detail','方案與和服詳情','/plans/:planId',public,[
 block('方案與搭配圖片','方案圖與所選和服／腰帶對應穿搭圖','left','image'),
 block('方案內容與搭配','方案名稱、價格、包含服務與選用攝影|女生選腰帶，情侶分別選兩件和服；保留帶入參數','right',controls=outfit_controls,actions=[action('以此方案預約','booking-store'),action('AI 預覽此造型','tryon'),action('加入造型收藏','','需登入並驗證 Email 後保存搭配'),action('查看外拍比較','photo-compare')])],layout='detail',source='Plans.tsx / PlanDetail、GarmentSelection、BeltSelection',rules=outfit_rules)
page('photo-compare','外拍服務比較','/photography',public,[
 block('不攝影','不加購攝影服務；NT$0','third'),
 block('室外拍攝','每筆 1～3 人共用一場|30 分鐘、20 張照片；目前示範價 NT$3,000|攝影師寄送雲端連結，交付依攝影師安排','third'),
 block('棚拍（現場洽詢）','內容與費用以實體門市為準|不納入網站報價與付款','third'),
 block('回到原操作','從預約進入時回到原預約；從方案進入時回到原方案','bottom',actions=[action('返回方案詳情','detail'),action('返回預約','booking-addons')])],source='Information.tsx / Photography；正式站 /photography')
for id,name,route in [('stores','選一座城市，開始散策','/stores'),('store-detail','門市詳情','/stores/:storeId')]:
 page(id,name,route,public,[block(city+'門市','門市照片、名稱、地址、交通方式、營業時間','half','image',[action('選此門市預約','booking-store','帶入該門市')]) for city in (['東京・淺草','京都・祇園'] if id=='stores' else ['指定'])],source='StoreDirectory.tsx；Information.tsx / StoreDetail；正式站 /stores')
for id,name,route in [('login','歡迎回來','/login'),('register','開始你的和服旅程','/register'),('verify','驗證電子郵件','/verify-email'),('reset','重設密碼','/reset-password')]:
 controls=[] if id=='verify' else [field('電子郵件','email')]+([field('密碼','password')] if id in ['login','register'] else [])
 primary={'login':'登入','register':'建立會員帳號','verify':'寄送驗證信','reset':'寄送重設密碼信'}[id]
 page(id,name,route,'登入與帳號',[
  block('和服造型參考','桌機左側圖片；手機隱藏此圖片','left','image'),
  block(name,'完成登入及 Email 驗證後使用會員功能|保留 returnTo，回到原操作；照片同意另行取得','right',controls=controls,actions=[action(primary,'','線框不登入、不寄信、不建立帳號')]+([action('我已完成驗證，重新檢查','','刷新會員驗證狀態')] if id=='verify' else [])+[action('會員登入','login'),action('建立帳號','register'),action('忘記密碼','reset')])],layout='auth',source='Auth.tsx',access='登入前／驗證中')

page('tryon','預覽，屬於你的造型','/try-on',trial,[
 block('試穿方案','情侶方案顯示女生、男生兩張獨立照片與結果','hero',controls=[field('試穿方案',options=plans)]),
 block('人物照片與同意','單人正面全身照片；JPEG／PNG／HEIC，10 MB 以內，至少 256×256|原圖保存至刪除或替換；生成圖完成起保存 7 天',kind='image',controls=[field('我已取得照片當事人同意，並同意傳至 Google Cloud 處理','checkbox'),field('上傳照片','file')],actions=[action('上傳並檢查格式','','需先同意；上傳及格式檢查不扣生成次數'),action('刪除此人原圖','','只刪此人的原圖，不連動另一人')]),
 block('和服與腰帶','使用所選和服與腰帶對應的預製搭配圖試穿',controls=outfit_controls,actions=[action('確認生成試穿圖','tryon-working','本人另行確認後啟動任務')]),
 block('選用外拍場景','先完成和服試穿，再另外確認場景合成',controls=[field('選用外拍場景',options=scenes)],actions=[action('查看場景生成確認','scene')]),
 block('接續操作','網站每日 5 次、日本午夜重設；MCP 額度另計|確認先暫占，成功保存才扣次；結果不明不自動重送','bottom',actions=[action('跳過或帶入搭配，直接預約','booking-store'),action('加入造型收藏','','需有效搭配與會員資格'),action('我的生成圖','generations')])],source='TryOn.tsx；正式站 /try-on',access='公開檢視；上傳／生成需已驗證會員',rules=outfit_rules,actor='使用者本人同意照片處理，並另外確認每次生成')
page('tryon-working','AI 試穿生成中','/try-on（任務狀態）',trial,[
 block('任務狀態','排隊／生成中／結果待確認|顯示人物與搭配預覽，不虛構完成百分比',kind='image'),
 block('暫占與結果','單次任務獨立處理；不得因重新整理自動重送|完成後顯示結果，失敗則依服務回覆處理',actions=[action('檢視成功結果狀態','tryon-result'),action('返回試穿頁','tryon')])],source='TryOn.tsx；lib/tryOn.ts',access='已驗證會員',actor='系統自動執行：本人確認後，由背景服務處理生成')
page('tryon-result','AI 試穿結果','/try-on（結果狀態）',trial,[
 block('照片、和服與本次結果','人物原圖、對應和服／腰帶、同次生成圖|情侶結果分人顯示；AI 可能調整姿勢與鞋子',kind='image'),
 block('後續選擇','可選外拍場景、收藏搭配或帶入預約',controls=[field('外拍場景',options=scenes)],actions=[action('場景生成確認','scene'),action('加入造型收藏','','儲存搭配；不保留庫存'),action('直接預約','booking-store'),action('我的生成圖','generations')])],source='TryOn.tsx',access='已驗證會員',rules=outfit_rules)
page('scene','外拍場景生成確認','/try-on（場景操作）',trial,[
 block('來源試穿圖','使用這位旅客已完成的試穿結果','left','image'),
 block('選用場景','櫻花小徑或寺院庭園|此生成須另行確認，與網站試穿共用每日額度','right',controls=[field('場景',options=scenes[1:])],actions=[action('確認生成場景','scene-result','僅檢視結果狀態；不呼叫模型'),action('返回試穿','tryon-result')])],layout='detail',source='TryOn.tsx',access='已驗證會員',actor='使用者本人確認；之後系統自動執行場景合成')
page('scene-result','外拍場景結果','/try-on（場景結果）',trial,[block('場景結果','同一人物、所選搭配與場景的生成結果；供造型參考',kind='image'),block('接續操作','結果與原圖各自管理；實拍服務與 AI 圖片分開',actions=[action('以此搭配預約','booking-store'),action('我的生成圖','generations'),action('返回試穿','tryon')])],source='TryOn.tsx',access='已驗證會員')
page('generations','我的生成圖','/account/generations',member,[block('網站生成紀錄','圖片、狀態、生成／保存期限|生成圖完成起保存 7 天；沒有紀錄時顯示空狀態',kind='cards',actions=[action('重新整理圖片狀態','','重新讀取本人紀錄'),action('前往 AI 試穿','tryon'),action('移除這筆生成紀錄？','','開啟確認：生成中或待確認時不能移除；不刪本人原圖')])],source='Account.tsx / Generations',access='已驗證會員')
page('looks','我的造型收藏','/looks',trial,[block('造型收藏卡片','有效生成圖與搭配圖／商品圖|所選和服、女生腰帶、方案資訊；圖片到期不刪除搭配',kind='cards',controls=[field('選取比較（最多 3 個）','checkbox')],actions=[action('以此造型預約','booking-store'),action('取消收藏','','確認後只取消此收藏，不刪原圖或生成圖')]),block('比較選取','選擇 2～3 份本人收藏','bottom',actions=[action('比較所選造型','looks-compare'),action('更新收藏','','重新讀取本人收藏')])],source='Account.tsx / Looks',access='已驗證會員',rules=outfit_rules)
page('looks-compare','和服造型比較','/looks/compare；/plans/compare',trial,[block('造型 '+c,'對應圖片、方案、和服、女生腰帶與目前 TWD 價格|男生無配件；正式價格以預約報價為準','third','image',[action('以此造型預約','booking-store')]) for c in ['A','B','C（選取時顯示）']]+[block('回到收藏','少於 2 份時提示從收藏重新選擇','bottom',actions=[action('返回收藏','looks')])],source='Account.tsx / Compare',access='已驗證會員')

steps=[('booking-store','門市與人數'),('booking-date','日期時段'),('booking-outfits','逐人搭配'),('booking-addons','攝影加值'),('booking-contact','聯絡資料'),('booking-review','摘要確認')]
step_blocks=[
 block('門市與人數','每筆 1～3 人；情侶至少 2 人，同門市同時段',controls=[field('和服方案',options=plans),field('城市－指定門市',options=['東京・淺草店','京都・祇園店']),field('旅客人數',options=['1 位旅客','2 位旅客','3 位旅客'])]),
 block('日期與時段','日本當地體驗日期|目前開放未來 12 個月，每日更新；可用範圍以後端為準|只顯示可用場次；選日期不保留名額',controls=[field('日本當地體驗日期','date'),field('可預約時段',options=['依所選日期查詢可用時段'])]),
 block('逐位旅客搭配','每位旅客有角色、和服與對應搭配圖|女生可選腰帶；男生無配件|檢查門市、當日商品數量與全員需求；不足時保留其他選擇並提示',kind='cards',controls=outfit_controls),
 block('攝影加值','加購室外拍攝；方案已包含時不重複計價|棚拍於門市現場洽詢，不列入網站報價付款',controls=[field('加購室外拍攝／方案已包含室外拍攝','checkbox')],actions=[action('查看外拍比較','photo-compare')]),
 block('聯絡資料','姓名、電子郵件、含國碼電話',controls=[field('聯絡人姓名','text'),field('電子郵件','email'),field('聯絡電話（含國碼）','tel')]),
 block('摘要與報價','方案、門市、日本日期、人數、攝影與聯絡資料；帶入草稿時顯示逐人選擇|登入並驗證 Email、確認取消政策後取得正式報價|取得報價不扣款；確認報價後才保留商品與名額 10 分鐘',controls=[field('我已確認搭配、聯絡資料及取消退款政策','checkbox')],actions=[action('取得正式報價','','由後端計算；線框不建立報價'),action('確認報價並前往付款','payment','需有效報價與整筆保留成功')])]
for i,((id,name),content) in enumerate(zip(steps,step_blocks)):
    buttons=([action('上一步',steps[i-1][0])] if i else [])+([action('下一步',steps[i+1][0])] if i<5 else [action('重新開始預約','booking-store')])
    page(id,f'預約 {i+1}／6：{name}','/booking',booking,[content,
      block('你的旅程摘要','方案圖片與名稱、城市、旅客人數、統一尺寸|正式總價：取得報價後顯示|草稿不保留庫存，付款及正式保留完成後才成立預約','right','image'),
      block('步驟操作','返回前一步保留已選資料','bottom',actions=buttons+[action('選用 AI 造型預覽','tryon')])],layout='form',source='Booking.tsx；正式站 /booking',access='可先填資料；正式報價與付款需已驗證會員',rules=outfit_rules,step=i+1)
page('payment','信用卡付款與確認','/booking（六步後的付款狀態）',booking,[block('10 分鐘暫留','暫留建立後才開始倒數；重新整理不延長|期限結束後仍須由後端確認待確認交易狀態','hero'),block('TapPay 付款欄位','付款服務啟用時顯示 SDK 卡號、有效期限與安全碼欄位|線框不接收信用卡資訊',actions=[action('檢視付款確認中狀態','payment-pending')]),block('取消保留','未有待確認交易且允許取消時可返回摘要','bottom',actions=[action('取消保留並返回摘要','booking-review')])],source='Booking.tsx；components/PaymentFields.tsx',access='已驗證會員')
page('payment-pending','付款確認中','/booking（原訂單狀態）',booking,[block('原訂單狀態','訂單識別、付款處理狀態|銀行驗證中／返回後查核；不建立第二筆付款|中斷時可接續原付款驗證',actions=[action('檢視預約成功狀態','booking-complete'),action('檢視已確認失敗狀態','payment-failed')])],source='Booking.tsx',access='已驗證會員',actor='系統自動查核原訂單；銀行驗證由使用者本人完成')
page('payment-failed','付款失敗或保留到期','/booking（恢復狀態）',booking,[block('交易與資源狀態','明確失敗或已釋放時才能重新預約|結果待確認時禁止重付；保留所選搭配',actions=[action('返回摘要','booking-review'),action('我的預約','bookings')])],source='Booking.tsx',access='已驗證會員')
page('booking-complete','預約完成','/booking/complete/:bookingNo',booking,[block('正式預約成立','顯示後端預約編號與狀態；此線框不展示假成功單號',actions=[action('查看預約詳情與票券','booking-detail'),action('我的預約','bookings')])],source='Booking.tsx / BookingComplete',access='已驗證會員')
page('bookings','我的預約','/bookings',member,[block('目前預約／已封存','目前預約與已封存切換|門市、預約編號、日本時間、預約／付款狀態|符合條件時可封存或還原',kind='cards',actions=[action('查看預約詳情','booking-detail'),action('切換已封存','','切換列表篩選；不刪除資料')]),block('付款訂單通知','沒有預約編號但需要退款的付款訂單，分開顯示交易狀態|沒有紀錄時顯示空狀態，不填入假訂單')],source='Account.tsx / Bookings',access='已驗證會員')
page('booking-detail','預約詳情與到店票券','/bookings/:bookingNo',member,[block('預約明細','編號、狀態、指定門市、日本時間|逐位旅客和服／女生腰帶；統一尺寸|付款、退款及租借狀態',actions=[action('更新付款與退款狀態','','重新查核原單'),action('查看動態票券','voucher'),action('取消預約','cancel-booking'),action('封存／還原','','僅在符合條件時提供')])],source='Account.tsx / BookingDetail',access='已驗證會員')
page('cancel-booking','確認取消預約','/bookings/:bookingNo（確認視窗）',member,[block('退款試算與再次確認','顯示後端本次預估退款 TWD 金額|提交時重新計算；金額改變需重新確認|提交不代表退款完成',actions=[action('確認取消預約','','線框不送出取消'),action('返回預約詳情','booking-detail')])],source='Account.tsx / BookingDetail',access='已驗證會員',actor='使用者本人確認')
page('voucher','到店動態票券','/bookings/:bookingNo（票券視窗；可帶 ticket=1）',member,[block('動態 QR 與核銷碼','只在可使用且未到期時顯示；線框不產生有效票券|每筆一張、5 分鐘更新、僅核銷一次','main','qr'),block('到店規則','本人至指定門市|預約當天日本時間皆可報到與核銷，跨日失效|更新票券不延長日期',actions=[action('關閉票券','booking-detail')])],source='Account.tsx / BookingDetail、TicketCode；Guide.tsx；正式站 /guide',access='已驗證會員')
page('account','會員中心','/account',member,[block('帳號狀態','登入 Email 與驗證狀態|會員導覽：帳號、預約、收藏、生成圖、AI 小幫手',actions=[action('完成 Email 驗證','verify'),action('重設密碼','reset'),action('登出','','線框不變更登入狀態'),action('檢查永久刪帳條件','delete-account')])],source='Account.tsx / Account',access='已驗證會員')
page('mcp','連接自己的 AI 小幫手','/account/mcp',member,[block('不需 token：下載與使用小幫手','KINU TABI 2.0.3|查詢門市、方案、和服、庫存、時段與看圖選款|下載 → 依套件指令安裝公開連線 → 重開後查詢','half',actions=[action('下載小幫手 2.0.3','','正式網站提供套件；線框不下載'),action('複製安裝指令','','僅展示按鈕位置'),action('檢視對話選款流程','mcp-request')]),block('需要 token：會員功能','本人草稿、照片管理、AI 試穿與額度|本人 token 有效 90 天，完整值只在建立時顯示一次','half',actions=[action('首次建立／重建／撤銷','','需本人再次確認；線框不建立或撤銷憑證')]),block('限制與回網站確認','公開選款不扣生成次數、不保留庫存|MCP 生成每日 3 次，結果日本午夜到期|六步資料完成後回官網確認、報價與付款','bottom')],source='Account.tsx / MCP；正式站 /account/mcp')
page('mcp-request','MCP ① 對話提出需求','AI 對話端（非網站路由）','MCP 對話選款',[block('使用者提出需求','依實際門市、人數、方案與日期詢問，不把示範需求當成已選資料'),block('助手開啟選款工具','助手呼叫 start_outfit_selection，並等待結果|宿主支援內嵌時顯示卡片，否則開專用選款頁',actions=[action('檢視選款介面','mcp-picker')])],source='mcp-preview/selection_bridge.py；backend/app/catalog_mcp.py',actor='使用者本人提出需求 → 助手操作：啟動選款')
page('mcp-picker','MCP ② 逐人看圖選款','MCP 選款介面（內嵌或專用頁）','MCP 對話選款',[block('旅客選擇','每位旅客分別選款，保留同一工作階段',controls=[field('旅客',options=['旅客 1','旅客 2（雙人時）','旅客 3（三人時）'])]),block('和服與腰帶卡片','和服圖片、款式名稱與可用資訊|女生可換腰帶；男生固定搭配，不顯示可選配件',kind='cards',controls=outfit_controls),block('確認送回','顯示每人的搭配摘要；本人確認後送回原對話','bottom',actions=[action('確認選擇並送回對話','mcp-return')])],source='backend/app/catalog_mcp.py；mcp-preview/selection_bridge.py',actor='使用者本人操作：逐人選款、換腰帶、確認送回',rules=outfit_rules)
page('mcp-return','MCP ③ 原對話收到搭配','AI 對話端（非網站路由）','MCP 對話選款',[block('系統回傳完成','等待工具回傳 completed，包含逐人和服與腰帶|pending 不代表完成；不能要求重新貼選擇結果'),block('助手接續預約資料','簡短確認各人搭配，只問尚缺的六步資料|完整摘要經本人確認後，才導回網站或建立本人草稿',actions=[action('檢視網站摘要','booking-review'),action('返回需求畫面','mcp-request')])],source='mcp-preview/selection_bridge.py；plugin-distribution/skills/kinu-tabi-booking',actor='系統自動回傳 → 助手接續詢問 → 使用者本人確認摘要')
page('delete-account','永久刪除帳號','/account（條件檢查與確認視窗）',member,[block('未結事項檢查','有未結交易／履約等事項時阻擋並顯示原因'),block('刪除影響與確認','本站帳號與對應資料；立即撤銷 MCP token|受管備份最遲 10 天清除，保留去識別刪除紀錄|不代刪外部 AI 或金流副本',controls=[field('再次輸入登入密碼','password'),field('我了解影響並確認永久刪除','checkbox')],actions=[action('確認永久刪除','','線框不刪除任何資料'),action('返回會員中心','account')])],source='Account.tsx / Account',access='已驗證會員＋重新驗證',actor='使用者本人確認')

admin_defs=[
 ('admin-login','後台登入','/login?returnTo=%2Fadmin','登入與角色驗證|一般會員登入不等於有後台權限','Auth.tsx；StaffGate'),
 ('admin-bookings','預約管理','/admin/bookings','日期與關鍵字查詢；目前預約／已封存|預約卡片、門市、時間、搭配、狀態與封存／還原','Admin.tsx'),
 ('admin-orders','付款交易','/admin/orders','付款交易列表與關鍵字查詢|原訂單／預約識別、付款與退款狀態；款項不明時顯示待查核','Admin.tsx；AdminOrderCard.tsx'),
 ('admin-detail','後台預約詳情','/admin/bookings/:recordId','所屬門市、日本時間、聯絡與旅客搭配|預約、付款、退款、租借、分配庫存與通知／操作紀錄','Admin.tsx；AdminOrderCard.tsx'),
 ('admin-checkin','本人報到／核銷','/admin/checkin','先選預約、核對本人與到場旅客，確認報到|再輸入 QR 內容或核銷碼，確認核銷|預約當天皆可核銷；失效、跨店或已用時顯示錯誤','Admin.tsx'),
 ('admin-inventory','實體庫存','/admin/inventory','目前門市、日期、搜尋商品名稱／庫存編號|男生和服、女生和服、女生腰帶|總件數、預約與整備狀態；查看單件紀錄','InventoryManager.tsx；StoreOperations.tsx'),
 ('admin-inventory-detail','單件庫存整備','/admin/inventory（單件操作）','選擇單件衣服、處理方式與原因|清潔、維修、停用或整備完成恢復可用|確認更新狀態；操作成功後更新列表','InventoryManager.tsx'),
 ('admin-rentals','出借與歸還','/admin/rentals','先選預約，顯示已分配商品與聯絡人|選擇交付／歸還品項，記錄交付時間與處理原因|歸還後可銜接整備；只處理所選單據','Admin.tsx；RentalItems.tsx'),
 ('admin-slots','接待與攝影名額','/admin/slots','查詢日本日期的場次與可用名額|維護和服預約人數上限、外拍人數上限及開放狀態|依伺服器檢查既有占用，確認後儲存','StoreOperations.tsx；Admin.tsx'),
 ('admin-catalog','商品與方案','/admin/catalog','依資源分類讀取列表、查詢商品|顯示名稱、TWD 價格與啟用狀態|選取記錄後開維護表單','Admin.tsx；CatalogEditor.tsx'),
 ('admin-editor','商品／方案資料維護','/admin/catalog/:recordId','名稱、台幣價格、啟用／上架|方案適用時顯示內含攝影可退金額|確認儲存；不是任意圖片、場景或季節編輯器','CatalogEditor.tsx'),
 ('admin-refund','取消與退款','/admin/refunds','先選預約查看原付款與退款紀錄|會員取消依取消規則；商家取消與攝影取消依後端試算|須有授權，確認原因與金額後處理；不宣稱已入帳','Admin.tsx；BookingTransactions.tsx')]
for id,name,route,lines,src in admin_defs:
 acts=[action('查看預約詳情','admin-detail')] if id=='admin-bookings' else [action('檢視操作說明','','此為線框，不修改庫存、付款、票券或會員資料')]
 page(id,name,route,admin,[block(name,lines,kind='table',actions=acts)],source=src,access='授權門市人員／管理員',rules=['頁面可見及操作權限依後端驗證；線框不列出真實會員、訂單或 token。'],actor='門市人員本人操作；系統驗證權限與資料後執行')
page('guide','服務與預約須知','/guide','說明與政策',[block(title,lines) for title,lines in [
 ('探索和服方案','公開瀏覽與選款；統一尺寸、女生腰帶、每筆 1～3 人'),('會員與 AI 造型預覽','會員功能須登入並驗證 Email|照片同意與每次生成確認分開'),('方案內容與選用服務','依方案列明著裝協助與服務；已含項目不重複計價'),('預約與付款','確認 TWD 報價 → 建立暫留 → 本人付款 → 系統確認成立'),('到店報到與歸還','本人持動態票券到指定門市|預約當天日本時間皆可報到核銷；歸還後檢查整備'),('實拍照片交付','攝影師寄送雲端連結，交付時間依安排；與 AI 圖片不同')]],source='Guide.tsx；正式站 /guide')
articles={
 'faq':('常見問題','/faq','AI 是否必用、尺寸、配件、情侶照片、人數與取消等問題折疊展開|目前不提供關鍵字搜尋'),
 'about':('絹と旅、その一日を記憶に','/about','和服租借、AI 預覽與門市預約的專案概念|東京與京都，清楚的方案、預覽與收藏比較'),
 'contact':('聯絡我們','/contact','正式商家聯絡與客服資訊尚待提供，頁面保留此說明|不在公開入口接收本人照片、卡號、密碼或 token'),
 'privacy':('隱私權與照片使用','/privacy','產品規格說明稿；正式政策待營運確認|本人同意與每次生成確認分開|原圖至刪除／替換，網站結果 7 天，MCP 圖日本午夜到期|帳號與外部副本的處理範圍'),
 'cancellation':('取消與退款','/cancellation','距日本開始時間超過 7×24 小時全退，等於或少於不退|改期須取消原單再新建|商家取消全退；攝影取消依後端退攝影費，租借仍有效|提交申請不代表退款已完成'),
 'terms':('服務條款','/terms','產品規格說明稿；正式營運條款尚待確認|每筆 1～3 人、同門市同時段、TWD 計價|統一尺寸、女生腰帶、男生無配件|預約當天本人報到核銷，QR 每 5 分鐘更新')}
for id,(name,route,lines) in articles.items():
 page(id,name,route,'說明與政策',[block(name,lines),block('接續操作','探索方案或開始預約','bottom',actions=[action('探索方案','plans'),action('開始預約','booking-store')])],source='Information.tsx；data/catalog.ts',rules=['政策與商家資訊保留網站現有文件狀態，不把尚待確認的營運內容改成已完成。'])

single = next(p for p in pages if p['id']=='tryon')
couple = copy.deepcopy(single)
couple.update(id='tryon-couple',name='情侶試穿：兩人獨立照片',route='/try-on（情侶方案）',layout='couple')
couple['blocks']=[block('試穿方案','兩位旅客各自上傳、確認與生成，不以一張合照代替','hero',controls=[field('試穿方案',options=[plans[1],plans[0],plans[2]])])]
for role in ['女生','男生']:
    controls=[field('我已取得'+role+'照片當事人同意','checkbox'),field('上傳'+role+'照片','file'),field(role+'和服（統一尺寸）',options=garments if role=='女生' else ['深藍素雅和服','黑底細點和服','茶棕細紋和服'])]
    if role=='女生':controls.append(field('腰帶（女生選用）',options=belts))
    couple['blocks'].append(block(role+'造型','獨立照片、原圖刪除、所選和服及本次結果|'+('女生可選腰帶' if role=='女生' else '男生無可選配件'),'half','image',actions=[action('確認生成'+role+'試穿圖','tryon-working'),action('刪除此人原圖','','只影響此人的照片')],controls=controls))
couple['blocks'].append(copy.deepcopy(single['blocks'][-1]))
pages.insert(pages.index(single)+1,couple)

for p in pages:
    if not p['source']: raise ValueError(p['id'])
ids={p['id'] for p in pages}
for p in pages:
    for b in p['blocks']:
        for a in b['actions']:
            if a['target'] and a['target'] not in ids:raise ValueError(a)
(ROOT/'screens.json').write_text(json.dumps(pages,ensure_ascii=False,indent=2)+'\n')
html=re.sub(r'(<script type="application/json" id="wf-data">).*?(</script>)',lambda m:m[1]+json.dumps(pages,ensure_ascii=False).replace('</','<\\/')+m[2],base,flags=re.S)
html=html.replace('逐頁線框稿 · 2026/10/16','現行網站 Wireframe · 2026/11/28').replace('低擬真配置提案 · 按鈕僅切換線框／顯示操作說明，不執行正式業務','依目前網站與程式整理的介面文件 · 點選只切換線框，不送出資料、不執行生成或交易')
html=html.replace("let current='detail', mobile=false;","let current='home', mobile=false;")
html=html.replace("const order=p.layout==='detail'?['hero','left','right','main','bottom']:['hero','left','main','right','bottom'];\n    const ordered=[...p.blocks].sort((a,b)=>order.indexOf(a.position)-order.indexOf(b.position));","const ordered=p.blocks;")
html=html.replace("const positions={hero:'01 頂部／主視覺',left:'左欄 → 手機上方',main:'主要內容區',right:'右欄 → 手機主內容後',bottom:'下方／主要操作區'};","const positions={hero:'頂部區塊',left:'左欄／手機上方',main:'主要內容',right:'右欄／手機主內容後',bottom:'接續操作',half:'並列區塊／手機依序',third:'並列卡片／手機依序'};")
html=html.replace("input.append(el('option','請選擇（線框位置）'));","(c.options?.length?c.options:['請選擇（線框位置）']).forEach(value=>input.append(el('option',value)));")
html=html.replace("input.id=id;", """input.id=id;
        field.dataset.label=c.label;
        if(c.label==='試穿方案'&&['tryon','tryon-couple'].includes(p.id))input.addEventListener('change',()=>{current=input.value==='情侶和服方案'?'tryon-couple':'tryon';render();});
        if(c.label==='和服角色')input.addEventListener('change',()=>{const male=input.value==='男生和服';panel.querySelectorAll('.wire-field').forEach(f=>{if(f.dataset.label==='腰帶（女生選用）')f.hidden=male;if(f.dataset.label==='和服（統一尺寸）'){const garment=f.querySelector('select');garment.replaceChildren();(male?['深藍素雅和服','黑底細點和服','茶棕細紋和服']:['白底紅花和服','白底紫玫瑰和服','暖橘花卉和服']).forEach(name=>garment.append(el('option',name)));}});});""")
html=html.replace("nav.append(el('span','KINU TABI','brand'));","nav.append(button('KINU TABI','home',''));nav.firstChild.classList.add('brand');nav.append(button('預約','booking-store',''),button('中／EN','','正式網站提供語言切換；線框使用繁體中文'));")
html=html.replace("const menu=button('選單','','開啟／收合主導覽');menu.classList.add('mobile-menu');menu.addEventListener('click',()=>nav.classList.toggle('menu-open'));nav.append(menu);","const menu=el('button','MENU','mobile-menu');menu.type='button';menu.setAttribute('aria-expanded','false');menu.addEventListener('click',()=>{const open=nav.classList.toggle('menu-open');menu.setAttribute('aria-expanded',String(open));});nav.append(menu);")
html=html.replace("[['探索方案','plans'],['AI 試穿','tryon'],['門市','stores'],['我的造型','looks'],['會員','account'],['立即預約','booking-store']]","[['探索方案','plans'],['AI 試穿','tryon'],['我的造型','looks'],['會員帳號','account'],['門市','stores'],['使用流程','guide']]")
html=html.replace("navItems.forEach(([label,target])=>nav.append(button(label,target,'',label==='立即預約')));","navItems.forEach(([label,target])=>{const item=button(label,target,'');item.classList.add('menu-item');nav.append(item);});")
html=html.replace("const mobileNav=root.querySelector('#wf-mobile-nav');mobileNav.replaceChildren();mobileNav.hidden=admin;\n    [['首頁','home'],['方案','plans'],['試穿','tryon'],['收藏','looks'],['預約','booking-store']].forEach(([l,t])=>mobileNav.append(button(l,t,'')));","const mobileNav=root.querySelector('#wf-mobile-nav');mobileNav.replaceChildren();mobileNav.hidden=true;")
html=html.replace("regions.classList.toggle('has-left'", "if(p.step){const progress=el('ol',undefined,'booking-progress');progress.setAttribute('aria-label','預約六步');['門市與人數','日期時段','逐人搭配','攝影加值','聯絡資料','摘要確認'].forEach((name,i)=>{const item=el('li',(i+1)+' '+name);if(i+1===p.step)item.setAttribute('aria-current','step');progress.append(item);});regions.append(progress);}\n    if(p.actor){const actor=el('div',p.actor,'actor');regions.append(actor);}\n    regions.classList.toggle('has-left'")
html=html.replace("notes.append(el('p','API：'+(p.api.join('；')||'靜態內容，無須為閱讀行為另增 API')));","notes.append(el('p','文件操作不執行 API；實際服務契約請見專案 API 與 MCP 文件。'));")
html=html.replace("const id='field-'+p.id+'-'+block.position+'-'+index;","const id='field-'+p.id+'-'+ordered.indexOf(block)+'-'+index;")
html=html.replace("a.effect+(a.target?' → '+byId.get(a.target).name:'')","a.effect+(a.target?' → 文件畫面：'+byId.get(a.target).name:'')")
html=html.replace("function showFeedback(text){", "function showFeedback(text){")
extra='''
<style>
#kinu-wireframes .review-toolbar {padding-right:0}
#kinu-wireframes .region[data-position="half"],#kinu-wireframes .regions[data-layout="auth"] .region {grid-column:span 6}
#kinu-wireframes .region[data-position="third"] {grid-column:span 4}
#kinu-wireframes .site-nav button {display:block!important}
#kinu-wireframes .site-nav button.menu-item {display:none!important}
#kinu-wireframes .site-nav.menu-open button.menu-item {display:block!important}
#kinu-wireframes .mobile-menu {display:block}
#kinu-wireframes .booking-progress {grid-column:1/-1;display:grid;grid-template-columns:repeat(6,minmax(0,1fr));list-style:none;gap:8px;padding:0;margin:0 0 12px}
#kinu-wireframes .booking-progress li {padding:12px 4px;border-bottom:2px solid var(--wf-line);font-size:12px}
#kinu-wireframes .booking-progress li[aria-current] {font-weight:700;border-color:var(--wf-ink)}
#kinu-wireframes .actor {grid-column:1/-1;border-left:3px solid var(--wf-ink);padding:10px 14px;background:var(--wf-panel)}
#kinu-wireframes .device.mobile .booking-progress {grid-template-columns:1fr}
#kinu-wireframes .device.mobile .regions .region {grid-column:1/-1}
@media(max-width:600px){#kinu-wireframes .booking-progress{grid-template-columns:1fr}}
</style>
'''
html=html.replace('</body>',extra+'</body>')
(ROOT/'index.html').write_text(html)
print(f'Updated {len(pages)} pages/states; archived original; wrote screens.json and index.html.')
