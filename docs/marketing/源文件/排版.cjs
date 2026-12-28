const fs=require('fs'),path=require('path'),p=[null,...JSON.parse(fs.readFileSync('内容.json','utf-8'))], css=fs.readFileSync('印刷样式.css','utf-8')
const url='https://github.com/jerry317395616/tongjianyun'
const img=(key,cls='',style='')=>'<img class="'+cls+'" style="'+style+'" src="assets/'+key+'.png" alt="'+key+'">'
const mark='<div class="mark">'+img('logo')+'童健云 <span class="eng">TONGJIANYUN</span></div>'
const digits=x=>String(x).padStart(2,'0')
const phones='<div class="phones">'+['home','tasks','apps'].map(x=>img('mobile-'+x)).join('')+'</div>'
const folio=['','','MEAL SERVICE','WORKFLOW','PLATFORM','OPERATIONS','SUPERVISION','SCHOOL','NUTRITION','PURCHASING','INVENTORY','FOOD SAFETY','FINANCE','AI MANAGEMENT','AI INSPECTION','VISUAL REVIEW','MOBILE','SUPPLIERS','FAMILIES','INTEGRATIONS']
const head=(title,lead)=>'<header><h2>'+title+'</h2><p>'+lead+'</p></header>'
const list=(arr,kind='rows')=>'<div class="'+kind+'">'+arr.map(([k,v],i)=>'<article>'+(kind==='sequence'?'<strong>'+digits(i+1)+'</strong>':'')+'<div><h3>'+k+'</h3></div>'+(kind==='sequence'?'':'<p>'+v+'</p>')+'</article>').join('')+'</div>'
const seq=(arr)=>'<div class="sequence">'+arr.map(([k,v],i)=>'<article><strong>'+digits(i+1)+'</strong><div><h3>'+k+'</h3><p>'+v+'</p></div></article>').join('')+'</div>'
const cols=(arr)=>'<div class="cols '+(arr.length===3?'three':'')+'">'+arr.map(([k,v])=>'<article><h3>'+k+'</h3><p>'+v+'</p></article>').join('')+'</div>'
const fig=(k,ht,cap='',cls='photo',position='50%')=>'<figure class="'+cls+'">'+img(k,'','height:'+ht+'px;object-position:'+position)+(cap?'<figcaption>'+cap+'</figcaption>':'')+'</figure>'
const stats=(arr)=>'<div class="numbers">'+arr.map(([n,u,l],i)=>'<div class="'+(i==2?'hi':'')+'"><b>'+n+'</b>'+u+'<label>'+l+'</label></div>').join('')+'</div>'
const qr=(id,title,copy)=>'<a href="'+url+(id==='demo'?'/releases/tag/v2.0.1':'')+'">'+img(id)+'<b>'+title+'</b><p>'+copy+'</p></a>'
const codes='<div class="codes">'+qr("qr","扫码查看开源项目","功能清单、安装指南和界面图集")+qr("demo","扫码查看 90 秒演示","v2.0.1 早期版本发布页")+'</div>'
const title='校园食品安全与<br>营养膳食智慧管理平台'
const slogan='让每一餐都有据可查，让每一个孩子吃得更安心。'
const cover='<section class="cover">'+mark+'<h1>'+title+'</h1><p>'+slogan+'</p>'+img('cover','hero')+'</section>'
const back='<section class="back deep">'+mark+'<main>'+head(p[20].title,p[20].lead)+fig('canteen-profile-dining',196,'','photo')+codes+'<a class="url" href="'+url+'">github.com/jerry317395616/tongjianyun</a><p style="font-size:14px">本册介绍开发分支的功能。界面采用演示数据，插图为情景示意。<br>使用外部模型、视频和传感设备前，请核对接入条件、授权范围与费用。</p></main></section>'
function page(i,n=i,custom=null){
 if(i===1)return cover;if(i===20)return back;
 const a=custom||p[i],P=a.points,F=(h,cls='photo',cap=a.cap)=>fig(a.img,h,cap,cls),S=(h)=>F(h,'screen')
 let box='',theme=a.theme||({3:'mist',5:'navy',10:'mist',12:'cream',13:'deep',14:'navy',15:'night',16:'mist',17:'cream'}[i]||'')
 if(a.box)box=a.box
 else switch(i){
 case 2:box=F(399,'photo full')+list(P,'rows tight')+'<div class="chapters"><span><b>03–07</b>学校与区域管理</span><span><b>08–12</b>食谱、采购与日结</span><span><b>13–15</b>AI 辅助与人工复核</span><span><b>16–19</b>移动作业与多方协作</span></div>';break;
 case 3:box=F(231,'photo full')+stats([['30','人','当日出勤'],['4','餐','实际供餐'],['120','人餐','累计就餐人次']])+list(P);break;
 case 4:box=F(418,'photo full')+list(P);break;
 case 5:box=F(437,'screen noborder')+list(P,'rows tight');break;
 case 6:box=S(431)+cols(P);break;
 case 7:box=S(427)+list(P);break;
 case 8:box=S(427)+list(P,'rows tight');break;
 case 9:box=S(427)+list(P);break;
 case 10:box=F(263,'photo full')+seq(P);break;
 case 11:box='<div class="samples"><div><div class="large"><strong>10</strong>份留样</div><p>每份 150 克，共 1,500 克。<br>以下为示范园四餐的模拟记录。</p></div>'+img('dish-recipe-bowl')+'</div><div class="samplelist">'+[['早餐','猪肉包、白灼生菜、煮鸡蛋',3],['早点','香蕉',1],['午餐','绿豆米饭、菠菜豆腐汤、香菇油菜烩豆腐、芋头蒸排骨',4],['午点','酸奶、开心果',2]].map(([l,v,n])=>'<div><b>'+l+'</b><span>'+v+'</span><span>'+n+' 份</span></div>').join('')+'</div>'+cols(P.slice(1));break;
 case 12:box='<div class="calc">'+[['当日验收入库','27.093 千克，20 行收货明细','264.52'],['从原库存领用面粉','0.900 千克','5.40'],['当日食材耗用','27.993 千克，领料全部耗用','269.92']].map(([k,c,v])=>'<div><span>'+k+'<em>'+c+'</em></span><b>¥ '+v+'</b></div>').join('')+'</div>'+stats([['30','人','当日就餐人数'],['9.00','元','平均每人每天'],['2.25','元','平均每人每餐']])+'<p style="font-size:16px">2026 年 12 月 28 日示范园演练中，30 人各用 4 餐，共 120 人餐。两项平均成本均按 269.92 元计算，分别以就餐人数和就餐人次为分母。</p>';break;
 case 13:box=S(490)+cols(P);break;
 case 14:box=F(475,'photo full')+cols(P);break;
 case 15:box=S(458)+list(P,'rows tight');break;
 case 16:box=phones+cols(P);break;
 case 17:box=F(262,'photo full')+seq(P);break;
 case 18:box=F(265,'photo full')+seq(P);break;
 case 19:box='<div class="half">'+img('login-classroom')+'<div>'+P.slice(0,2).map(x=>'<h3>'+x[0]+'</h3><p>'+x[1]+'</p>').join('')+'</div></div>'+list([['本地部署','学校可基于 Frappe 和 ERPNext 部署童健云，配合 Education 管理学年、班级和在读名册。'],['硬件接入','先核对摄像头、秤具和传感器协议，再用现场读数验证设备、时间和单位。'],['智能服务','本地规则可独立运行。启用 DeepSeek 等服务前，请确认发送内容、费用和资料保留范围。']]);break;
 }
 return '<section class="page'+i+' '+theme+'"><div class="mast"><span>'+a.sec+'</span><span class="eng">'+(a.en||folio[i])+'</span></div><main>'+head(a.title,a.lead)+box+'</main><footer>'+img("logo")+'<aside>'+(a.note||"童健云　校园食品安全与营养膳食智慧管理平台")+'</aside><b>'+digits(n)+'</b></footer></section>'
}
function write(file,str,extra=''){fs.writeFileSync(file+'.html','<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>童健云　'+file+'</title><style>'+css+extra+'</style></head><body>'+str+'</body></html>')}
write('完整版',Array.from({length:20},(_,i)=>page(i+1)).join(''))
write('重点页',[1,4,5,14].map(i=>page(i)).join(''))

const compact=[
cover,
page(4,2),
page(3,3,{sec:'食谱、采购与日结',en:'MEAL SERVICE',title:'一份食谱，牵动四个岗位',lead:'示范园有 3 个班、30 名孩子，每人当天用 4 餐。保健、采购、厨房与财务人员依据同一份供餐计划分工。',box:fig('meal',374,'示范园午餐场景示意','photo full')+list([['保健人员','按每份配方和各餐人数核算用量，检查营养指标和资料缺口。'],['采购与验收人员','扣除库存后下单，按批次验收。当天收货 17 种食材，共 264.52 元。'],['厨房人员','另领用原库存面粉 0.900 千克，价值 5.40 元。当天共留样 10 份。'],['财务人员','按 264.52 元核对收货，按 269.92 元核算食材耗用。平均每人每餐约 2.25 元。']],'rows tight'),note:'2026 年 12 月 28 日示范园模拟演练，按当日领料全部耗用计算。'}),
page(6,4),
page(5,5),
page(14,6,{sec:'AI 智能管理、巡检与核验',en:'HUMAN REVIEW',title:'系统提示差异，工作人员核实原因',lead:'学校可以先运行本地规则，再按需要接入模型和设备。工作人员查看来源记录，判断是否需要现场核对或发起整改。',box:fig('patrol',396,'后厨巡检场景示意','photo full')+list([['智能管理','检查库存缺口、采购进度和日结事项。定时检查默认关闭，可按需开启。'],['智能巡检','从授权点位抽帧，识别疑似问题。值班人员确认后安排整改并复核。'],['视觉核验','对照班级反馈与就餐计数，核实教职工通行记录。视觉结果不会自动写入正式考勤。']]),note:'视觉采集默认关闭。视频、硬件和模型服务需单独配置和授权。'}),
page(16,7,{sec:'校内外协作',en:'COLLABORATION',title:'学校、供应商和家长各有入口',lead:'校内人员按岗位处理现场工作。供应商和家长使用各自的门户，能看到的内容取决于档案绑定和授权范围。',box:phones+cols([['学校','打开移动工作台，扫码验收、登记留样或复核待办。'],['供应商','提交报价、分批配送、确认对账并上传发票。'],['家长','查看学校已公示的食谱与食安资料，预约陪餐。']]),note:'移动端界面使用示范数据。扫码和拍摄需要设备支持与相机权限。'}),
back]
write('精简版',compact.join(''))
write('海报','<section class="poster">'+mark+'<h1>'+title+'</h1><p>'+slogan+'</p>'+img('cover','visual')+'<div class="posterFoot"><div><b>从一份食谱，查到一日收支</b><p>学校管理　区域监管　AI 巡检　家校协作</p><span>扫码查看产品界面与试用指南</span></div><a href="'+url+'">'+img('qr')+'</a></div></section>',`
.poster{background:linear-gradient(#f5fcf1,#d3f2e9)}.poster .mark{position:absolute;top:46px;left:55px}.poster h1{position:absolute;left:53px;top:135px;font-size:51px;z-index:2;line-height:1.2}.poster>p{position:absolute;left:56px;top:261px;font-size:22px;font-weight:500;color:#106749;z-index:2}.poster .visual{position:absolute;top:249px;left:0;width:100%;height:700px;object-fit:cover;object-position:center 46%}.poster:after{content:'';position:absolute;top:245px;left:0;right:0;height:75px;background:linear-gradient(#effaf0 0%,#effaf0 9%,transparent 100%)}
.posterFoot{position:absolute;bottom:0;left:0;right:0;display:flex;justify-content:space-between;align-items:center;color:white;background:#0a493a;padding:23px 56px 25px}.posterFoot img{width:130px}.posterFoot b{font-size:29px}.posterFoot p{font-size:18px;color:#ccf3db;margin:4px 0 17px}.posterFoot span{color:#fdd79d;font-size:16px}
`)
const feature=(label,title,lead,image,cap,cls='')=>'<article class="story '+cls+'"><small>'+label+'</small><h2>'+title+'</h2><p>'+lead+'</p>'+image+'<div class="caption">'+cap+'</div></article>'
let long='<article class="mcover">'+mark+'<h1>'+title+'</h1><p>让每一餐都有据可查，<br>让每一个孩子吃得更安心。</p>'+img("cover")+'</article>'
long+=feature('01　食谱与采购','今天该买多少食材？','班级确认人数，保健人员安排菜品。系统按带量配方算出需求，采购员扣除可用库存后再下单。',img('meal','photoM'),'午餐场景示意')
long+=feature('02　示范园一日演练','收货和耗用差了 5.40 元','30 名孩子各用 4 餐。除了当日收货，厨房还领用了 0.900 千克库存面粉。','<div class="mMoney"><p>当日收货<b>¥264.52</b></p><p>库存面粉<b>¥5.40</b></p><p>当日耗用<b>¥269.92</b></p></div>','每人每餐食材成本约 2.25 元，未实际付款。','tint')
long+=feature('03　区域监管中心','从辖区汇总查到学校记录','可按学校对比采购、供餐和留样情况。示例中有一所学校留样覆盖率为 75%，可进一步核实具体餐次。',img('region'),'区域监管看板示例，使用虚构数据。')
long+=feature('04　智慧食堂驾驶舱','在三维食堂里查看设备','值班人员可点选库房和加工区的设备，核对状态、监测读数和最近一次采集时间。',img('cockpit'),'界面数据为模拟值，实时监测需接入设备。','blue')
long+=feature('05　AI 巡检与核验','发现异常，再由人核实','授权点位可以按时段抽帧。值班人员核实线索，安排整改并复核。就餐人数有差异时，教师可回看班级反馈。',img('patrol'),'场景示意。视频与外部模型服务需另行配置和授权。','nightM')
long+=feature('06　移动工作台','现场登记，分岗办理','学校人员用手机扫码验收、登记留样。供应商和家长分别通过独立门户跟进配送或预约陪餐。','<div class="dual">'+img('mobile-home')+img('mobile-tasks')+'</div>','移动工作台演示界面，菜单随岗位变化。','tint')
long+='<article class="bottom"><div><h2>从一周食谱开始试用</h2><p>长按识别二维码<br>查看开源项目和安装指南</p></div>'+img('qr')+'</article>'
write('手机长图','<div class="m">'+long+'</div>',`
body{background:#fff;width:1080px}.m{width:1080px;color:#0d4236;font-size:40px}.m .mark{font-size:46px;gap:22px}.m .mark img{width:75px;height:75px}.m .eng{font-size:23px}.mcover{padding:82px 72px 0;background:linear-gradient(#f9fdf5,#d4f3ea)}.m h1{font-size:83px;line-height:1.23;margin:75px 0 39px}.mcover p{color:#0c7250;font-size:44px;font-weight:580;line-height:1.5}.mcover>img{width:1080px;max-width:none;margin:-35px -72px 0;mask-image:linear-gradient(transparent,#000 13%)}
.story{padding:85px 72px 82px}.story small{display:block;font-size:31px;letter-spacing:3px;font-weight:650;color:#12734f}.m h2{font-size:65px;margin:23px 0 24px;font-weight:800}.story>p{line-height:1.62;margin:0 0 44px;color:#365b52;text-align:left}.story img{width:100%}.caption{font-size:28px;color:#4b6d61;margin-top:20px}.tint{background:#eef8ef}.blue,.nightM,.bottom{background:#0a253b;color:#f5fcfd}.nightM{background:#093c3e}.blue p,.nightM p,.bottom p{color:#d4eae9}.blue small,.nightM small{color:#8eebc8}.blue .caption,.nightM .caption{color:#bed8db}.mMoney p{display:flex;align-items:center;justify-content:space-between;color:#164538;border-bottom:2px solid #b7d6c8;padding:21px 0}.mMoney b{font-size:60px;letter-spacing:-2px}.mMoney p:last-child b{color:#b1521f}.dual{display:flex;justify-content:space-between;padding:0 12px}.dual img{width:47%;border:9px solid #163a32;border-radius:36px}.bottom{background:#0b4a39;display:flex;justify-content:space-between;align-items:center;padding:78px 72px 84px}.bottom h2{font-size:56px;margin:0 0 35px}.bottom img{width:255px}.bottom p{text-align:left;font-size:36px}
`)
