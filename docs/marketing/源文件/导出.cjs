const fs=require("fs"),path=require("path"),{pathToFileURL}=require("url");
const {chromium}=require('playwright');
const launch=()=>chromium.launch({headless:true,executablePath:process.env.TJY_CHROMIUM_PATH||undefined,args:["--disable-background-networking","--no-first-run","--hide-scrollbars","--no-default-browser-check"]});
process.chdir(__dirname);
const out=path.resolve('../成品');

const sharp=require("sharp")
async function screenPdf(b,f) {
 const page=await b.newPage({viewport:{width:794,height:1123},deviceScaleFactor:1})
 await page.goto(pathToFileURL(path.resolve(f+'.html')).href)
 await page.emulateMedia({media:'print'})
 for (const key of ['campus','cover','patrol','meal','login-classroom','meal-home-buying','meal-home-kitchen','meal-home-stock','weekly-menu-banner','family-menu-porridge','canteen-profile-dining','cockpit']) {
   const selector='img[src="assets/'+key+'.png"]'
   if(!await page.locator(selector).count()) continue;
   let bytes=await sharp('assets/'+key+'.png').resize({width:key==='cockpit'?1500:1050,withoutEnlargement:true}).flatten({background:'#fff'}).jpeg({quality:key==='cockpit'?91:84,chromaSubsampling:'4:4:4'}).toBuffer()
   await page.locator(selector).evaluateAll((arr,src)=>arr.forEach(i=>{i.src=src}), 'data:image/jpeg;base64,'+bytes.toString('base64'))
 }
 await page.evaluate(async()=>{await document.fonts.ready;await Promise.all([...document.images].map(i=>i.decode()))})
 const dest=out+'/童健云_'+f+'_轻量.pdf'
 await page.pdf({path:dest,preferCSSPageSize:true,printBackground:true,tagged:true,outline:true})
 console.log(f,fs.statSync(dest).size)
 await page.close()
}
fs.mkdirSync(out,{recursive:true})
require('./排版.cjs');
(async()=>{
let b=await launch()
try{
for(let f of ['完整版','精简版','重点页','海报','手机长图']){
 const mobile=f=='手机长图',poster=f=='海报',a=await b.newPage({viewport:{width:mobile?1080:794,height:1123},deviceScaleFactor:poster?3:1})
 await a.goto(pathToFileURL(path.resolve(f+'.html')).href);await a.emulateMedia({media:'print'})
 await a.evaluate(async()=>{await document.fonts.ready;await Promise.all([...document.images].map(i=>i.decode()))})
 const stats=await a.evaluate(()=>[...document.querySelectorAll('section')].map((s,i)=>{
 let a=s.querySelector('main'),f=s.querySelector('footer'),h=s.querySelector('h2'),rect=x=>x.getBoundingClientRect()
 if(!a)return '-';let children=[...a.children],gap=children.slice(1).map((k,j)=>rect(k).top-rect(children[j]).bottom)
 return [i+1,Math.ceil(a.scrollHeight-rect(a).height),Math.round(Math.min(...gap)),Math.round(rect(h).height)]
 }))
 console.log(f,JSON.stringify(stats))
 if(!mobile)await a.pdf({path:out+'/童健云_'+f+'.pdf',preferCSSPageSize:true,printBackground:true,tagged:true,outline:true})
 if(poster||mobile)await a.screenshot({path:out+'/童健云_'+f+'.png',fullPage:true})
 if(f==='完整版'||f==='精简版')await screenPdf(b,f)
 await a.close()
}
}finally{await b.close()}
})()
