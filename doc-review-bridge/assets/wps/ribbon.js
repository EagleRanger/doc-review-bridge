'use strict';
function api(){return window.Application||window.wps}
function clean(s){return String(s||'').replace(/[\s\u0000-\u001f]/g,'')}
function normPath(s){return String(s||'').replaceAll('/','\\').replace(/\\+$/,'').toLowerCase()}
function origin(){
 const app=api(),doc=app&&app.ActiveDocument;
 if(!doc||!doc.Path)throw Error('请在 WPS 文字中打开已保存的修订稿。');
 const dir=String(doc.Path).replace(/[\\/]+$/,''),name=String(doc.Name);
 if(!/\.docx$/i.test(name)||!dir||/^https?:/i.test(dir))throw Error('请打开本地 DOCX 修订稿。');
 const stem=name.replace(/\.docx$/i,'').replace(/[（(]\d+[）)]$/,'').trim().replace(/[_-]F1原文对照及依据[_-]高亮修订$/i,'');
 return {doc,name,dir,stem,key:normPath(dir+'\\'+name),file:stem+'_交互审阅.html'}
}
function codeOf(text){const t=String(text||"").trim();const k=t.match(/(R\d{3,5})(?=\s+[^｜\n]{1,15}｜(?:F1段|新增))/i)||t.match(/^(R\d{3,5})(?=\s|｜|[·:：])/i);return k?k[1].toUpperCase():''}
function sampleDb(raw){
 const pos=raw.indexOf('const db={"trackedName"'),end=raw.indexOf('const media=',pos);
 if(pos<0||end<0)throw Error('这不是配套的交互审阅页。');
 const data=JSON.parse(raw.slice(pos+9,end).trim().replace(/;$/,''));
 if(!data||!/^[\da-f]{64}$/i.test(data.id)||typeof data.trackedName!=='string'||!Array.isArray(data.groups)||!data.groups.length||
 !data.groups.every(g=>/^R\d{3,5}$/.test(g.code)&&codeOf(g.comment)===g.code&&Array.isArray(g.units)&&Array.isArray(g.pages)))throw Error('审阅页缺少批注索引。');
 return data
}
function listSources(a,fs){
 let ls=[];
 try{
  const ar=fs.readdirSync(a.dir);
  ls=Array.isArray(ar)?ar:JSON.parse(String(ar));
 }catch(e){return []}
 if(!Array.isArray(ls))return [];
 return [...new Set(ls.map(x=>typeof x==='string'?x:x.name||x.fileName||'').filter(n=>n&&!/[\\/:]/.test(n)&&!n.startsWith('~')&&/交互审阅.*\.html?$/i.test(n)))].sort((x,y)=>Number(y.startsWith(a.stem))-Number(x.startsWith(a.stem)))
}
function parseIndex(a){
 let n=a.doc.Comments.Count,byCode=new Map(),ordered=[],taken=new Set(),threads=[];
 if(!n)throw Error('当前文档没有可定位的 WPS 依据批注。');
 for(let i=1;i<=n;i++){
  let c=a.doc.Comments.Item(i),text=String(c.Range.Text||''),key=codeOf(text);
  if(!key||!text.includes('｜')){threads.push(i);continue}
  const x={code:key,i,text};
  if(byCode.has(key)){taken.add(key);continue}
  byCode.set(key,x);ordered.push(x)
 }
 for(let k of taken)byCode.delete(k);
 if(!byCode.size)throw Error('没有找到带 R 编号的原生依据批注。');
 return {n,byCode,ordered:ordered.filter(x=>byCode.has(x.code)),threads}
}
function verifySource(a,map,db){
 const matchName=db.trackedName===a.name;
 if(db.format==='review-bridge/1'&&!matchName)throw Error('审阅稿文件名不一致，请检查文档与审阅页是否属于同一版本。');
 const names=String(a.stem).match(/第[零一二三四五六七八九十百\d]+稿/);
 if(!matchName&&names&&db.versionName&&names[0]!==db.versionName)throw Error('稿次不同，已停止匹配。');
 if(!matchName&&db.projectTitle&&names&&!a.name.includes(db.projectTitle))throw Error('项目名称不同，已停止匹配。');
 let valid=0,bad=0;const anchors=new Set();
 for(const g of db.groups){
   const note=map.byCode.get(g.code);if(!note)continue;
   const x=clean(note.text),y=clean(g.comment);
   if(x===y||x.includes(y)){valid++;anchors.add(g.code)}
   else bad++;
 }
 const min=matchName?Math.min(3,db.groups.length):Math.min(10,db.groups.length);
 if(valid<min||valid/Math.max(valid+bad,1)<(matchName ? .65 : .94)||(!matchName&&valid<Math.min(db.groups.length,Math.max(3,Math.ceil(db.groups.length*.55)))))throw Error('该页的依据编号与当前文档不匹配。');
 return anchors
}
function resolve(a,rawInput,filename){
 const fs=api().FileSystem,map=parseIndex(a);
 const read=(name,raw)=>{
  if(raw===undefined)raw=fs.ReadFile(a.dir+'\\'+name);
  const db=sampleDb(raw),valid=verifySource(a,map,db);
  return {a,map,db,valid,name,raw,byCode:new Map(db.groups.map(g=>[g.code,g]))}
 };
 if(rawInput!==undefined)return read(filename,rawInput);
 const exact=a.dir+'\\'+a.file;
 if(fs.Exists(exact))return read(a.file);
 let candidates=listSources(a,fs);
 if(!candidates.length)throw Error('未找到同目录的“'+a.file+'”。');
 const close=candidates.filter(n=>n.startsWith(a.stem));if(close.length)candidates=close;
 if(candidates.length>6)throw Error('同目录有多份交互审阅页，请选定本次文件。');
 let match=null;
 for(let n of candidates){
   let item;try{item=read(n)}catch(e){continue}
   if(match)throw Error('同目录有多份匹配稿，请手动选择。');
   match=item
 }
 if(!match)throw Error('没有找到与该文档批注匹配的审阅页。');
 return match
}
function updateIndex(ctx){
 const a=origin();if(a.key!==ctx.a.key)throw Error('当前文档已切换。');
 ctx.a=a;
 if(a.doc.Comments.Count!==ctx.map.n)ctx.map=parseIndex(a)
}
function remark(ctx,code){
 updateIndex(ctx);
 let grab=()=>{const x=ctx.map.byCode.get(code);if(!x)return null;let c=ctx.a.doc.Comments.Item(x.i);return codeOf(c.Range.Text)===code?c:null};
 let c=grab();if(!c){ctx.map=parseIndex(ctx.a);c=grab()}
 if(!c)throw Error(code+' 已删除、编号重复或已改名。仅显示原始对照。');
 return c
}
function jump(ctx,code){
 const c=remark(ctx,code),r=c.Scope;
 if(!r)throw Error('WPS 未提供该批注的正文位置。');
 r.Select();
 try{api().ActiveWindow.ScrollIntoView(r.Paragraphs.Item(1).Range,true)}catch(e){try{api().ActiveWindow.ScrollIntoView(r,true)}catch(_){}}
 return code
}
function current(ctx,partial){
 updateIndex(ctx);const sel=api().Selection,doc=ctx.a.doc;
 const hit=t=>{const k=codeOf(t);return k&&ctx.byCode.has(k)&&ctx.map.byCode.has(k)?k:''};
 try{
   if(sel.StoryType===4){
     const direct=hit(sel.Paragraphs.Item(1).Range.Text);if(direct)return direct;
     const pos=sel.Start;
     let nearest=null,dist=Infinity;
     for(const x of ctx.map.ordered){
       const r=doc.Comments.Item(x.i).Range;
       const gap=Math.max(0,r.Start-pos,pos-r.End);
       if(gap<dist&&ctx.byCode.has(x.code)){nearest=x.code;dist=gap}
       if(gap===0)break
     }
     if(nearest)return nearest
   }
 }catch(e){}
 try{
  const collection=sel.Comments;
  for(let n=1;n<=Math.min(collection.Count,25);n++){
   let c=collection.Item(n),direct=hit(c.Range.Text);
   if(direct)return direct;
   try{direct=hit(c.Ancestor.Range.Text);if(direct)return direct}catch(e){}
   try{for(let j=1;j<=Math.min(c.Replies.Count,12);j++){direct=hit(c.Replies.Item(j).Range.Text);if(direct)return direct}}catch(e){}
  }
 }catch(e){}
 const at=sel.Start;let nearest='',gap=Infinity;
 let line=null;try{line=sel.Paragraphs.Item(1).Range}catch(e){}
 const lo=line?line.Start:at,hi=line?line.End:at;
 const posFor=x=>{if(!ctx.byCode.has(x.code))return;const c=doc.Comments.Item(x.i);if(!c)return;const r=c.Scope;
   const start=r.Start,end=r.End;
   const d=start<=hi&&end>=lo?Math.max(0,start-at,at-end):Math.max(0,start-at,at-end)+50000;
   if(d<gap){nearest=x.code;gap=d}};
 const ordered=ctx.map.ordered;
 let left=0,right=ordered.length;
 while(left<right){const mid=(left+right)>>1,ob=ordered[mid];if(doc.Comments.Item(ob.i).Scope.Start<at)left=mid+1;else right=mid}
 for(let i=Math.max(0,left-3);i<=Math.min(ordered.length-1,left+3);i++)posFor(ordered[i]);
 if(partial&&gap>=50000)return '';
 if(!nearest)throw Error('光标附近没有收到匹配的编号。');
 return nearest
}
function share(k,v){try{const s=api().PluginStorage;if(v===undefined)return s.getItem(k);s.setItem(k,String(v))}catch(e){}}
function sendLink(ctx,k){share('review-bridge-reveal',JSON.stringify({id:ctx.db.id,code:k,stamp:Date.now()}))}


var reviewUI,reviewContext=null,reviewPane=null,currentCode='',reviewState='查看依据',whenLast=0;
function OnAddinLoad(ui){reviewUI=ui;return true}
function RefreshRibbon(){try{reviewUI.InvalidateControl('rbNumber');reviewUI.InvalidateControl('rbFlag')}catch(e){}}
function labelCode(){return currentCode}
function iconFor(ctrl){return 'i/'+(ctrl.Id==='rbOpen'?'files':ctrl.Id==='rbLocate'?'locate':ctrl.Id==='rbPrev'?'back':ctrl.Id==='rbNext'?'next':'files')+'.svg'}
function requireProject(){
 const a=origin();
 if(!reviewContext||reviewContext.a.key!==a.key){
   currentCode='';reviewContext=null;
   let p=resolve(a);delete p.raw;reviewContext=p;
 }else updateIndex(reviewContext);
 return reviewContext
}
function goCode(text){
 const ctx=requireProject(),k=String(text).trim().toUpperCase().replace(/^R?/,'');
 if(!/^[0-9]{1,5}$/.test(k))throw Error('请输入批注编号，例如 R001。');
 const code='R'+k.padStart(3,'0');if(!ctx.byCode.has(code))throw Error('当前审阅页没有 '+code+'。');
 jump(ctx,code);currentCode=code;sendLink(ctx,code);RefreshRibbon();return true
}
function announce(e){window.alert(String(e.message||e));return false}
function changeCode(control,text){try{return goCode(text)}catch(e){return announce(e)}}
function registerPane(pane){
 const id=Number(pane.ID);
 if(Number.isSafeInteger(id)&&id>0)share('review-bridge-size-pane-id',id)
}
function showPage(){
 const app=api();
 if(reviewPane){try{registerPane(reviewPane);reviewPane.Visible=true;return true}catch(e){reviewPane=null}}
 const url=location.href.split('?')[0].split('#')[0].replace(/[^/]*$/,'pane.html');
 reviewPane=app.CreateTaskPane(url,'校审依据');
 if(!reviewPane)throw Error('WPS 暂未创建校审依据侧栏。');
 registerPane(reviewPane);
 reviewPane.Visible=true;
 try{
  const remembered=Number(share('review-bridge-size-last'));
  reviewPane.Width=Number.isFinite(remembered)&&remembered>=160&&remembered<=5000?Math.min(remembered,Math.max(560,(screen.availWidth||1600)*(window.devicePixelRatio||1)*.66)):516
 }catch(e){}
 return true
}
function openSources(){
 try{
  try{let ctx=requireProject();currentCode=current(ctx,false)||ctx.db.groups[0].code;sendLink(ctx,currentCode);RefreshRibbon()}catch(ex){reviewContext=null;currentCode='';RefreshRibbon()}
  return showPage()
 }catch(e){return announce(e)}
}
function bidAction(ctrl){
 try{
  const c=requireProject(),id=ctrl.Id;
  if(id==='rbLocate'){
    currentCode=current(c,false);sendLink(c,currentCode);RefreshRibbon();return showPage()
  }
  if(id==='rbFlag'){
    const k=currentCode||current(c,false),g=c.byCode.get(k);
    window.alert(g.comment);return true
  }
  let pos=c.db.groups.findIndex(g=>g.code===(currentCode||current(c,false)));
  for(pos+=id==='rbPrev'?-1:1;pos>=0&&pos<c.db.groups.length;pos+=id==='rbPrev'?-1:1){
   const code=c.db.groups[pos].code;if(c.map.byCode.has(code))return goCode(code)
  }
  throw Error('已到本稿批注边界。')
 }catch(e){return announce(e)}
}
function markActive(){
 try{
  if(!reviewContext)return;
  const a=origin();if(a.key!==reviewContext.a.key){reviewContext=null;currentCode='';RefreshRibbon();return}
  const msg=JSON.parse(share('review-bridge-at')||'null');
  if(msg&&msg.stamp>whenLast&&msg.id===reviewContext.db.id&&reviewContext.byCode.has(msg.code)){whenLast=msg.stamp;currentCode=msg.code;RefreshRibbon()}
 }catch(e){}
}
setInterval(markActive,1200);
