/* Shared rendering and history are read-only. The only votes live in the review tab. */
let live, records=[], recordPage=0, selected=0, traceSeq=0, lastHistory='', traceStamp='', compareTo=0
const statusNames={queued:'排队中',drawing:'生成中',vision:'等待机审',reviewing:'机审中',ready:'待验收',accepted:'已通过',failed:'机器拦截',rejected:'人工退回',probe:'回测完成'}
function statusOf(r){
 if(!r)return '待修订'
 if(!r.active&&r.state==='accepted')return '锚点停用'
 if(r.state==='accepted'&&r.code!=='ok')return '复核放行'
 if(r.retry>live?.now)return '等待重试'
 return statusNames[r.state]||r.state
}
function label(r){return data?.labels[r.kind]||r.kind}
function nameOf(r){return esc(r.person)+' · '+esc(label(r))+' v'+r.v}
function ts(t){return t?new Date(t*1000).toLocaleTimeString('zh-CN',{hour12:false}):''}
function dur(s){s=Math.max(0,s);return (s>=60?Math.floor(s/60)+'分':'')+s%60+'秒'}
function badge(r){return '<span class="flag '+r.state+'">'+statusOf(r)+'</span>'}
function openLink(r,body,cls=''){return '<a href="#trace/'+r.id+'" class="'+cls+'">'+body+'</a>'}
function figureOf(r,title,part='result'){
 const view=part==='input'||part==='anchor'||r?.code
 const url=r?'/trace/'+r.id+'/'+part:''
 const empty=r?statusOf(r):'尚未生成'
 return '<figure><figcaption>'+esc(title)+'</figcaption>'+(view?'<button class="inspect" data-src="'+url+'"><img alt="'+esc(title)+'" src="'+url+'"></button>':'<div class="waiting">'+empty+'</div>')+'</figure>'
}
function changePage(to){
 const match=to.match(/^trace\/(\d+)$/)
 const check=to.match(/^recheck(?:\/(\d+))?$/)
 page=match?'trace':check?'recheck':['live','issues','stats','library','lessons'].includes(to)?to:'review'
 if(check)openCheck(Number(check[1]||0))
 selected=match?Number(match[1]):0
 tab('[data-page]',$('[data-page="'+(match?'issues':page==='lessons'?'recheck':page)+'"]'))
 $$('main>section').forEach(n=>n.hidden=n.id!==page)
 traceStamp='';lastHistory='';compareTo=0
 if(data){paint();loadActivity()}
 if(page==='trace')$('#trace').innerHTML='<p>正在读取版本记录…</p>'
 window.scrollTo(0,0)
}
$$('[data-page]').forEach(b=>b.onclick=()=>{location.hash=b.dataset.page})
window.addEventListener('hashchange',()=>changePage(location.hash.slice(1)))
document.addEventListener('click',ev=>{
 const btn=ev.target.closest('[data-src]')
 if(btn)popup(btn.querySelector('img').alt,'',btn.dataset.src)
})
function drawLive(){
 const d=live
 if(!d||!data)return
 const idle=d.now-Number(d.health.heartbeat||0)>30
 const retry=d.errors.length+d.tuning.filter(t=>t.error).length
 const edits=d.tuning.filter(t=>!t.error)
 const busy=d.drawing.length||d.reviewing.length||edits.length
 const waiting=d.health.paused==='1'||!d.people
 const suspended=idle?'后台离线':waiting?'等待添加输入图':retry?retry+' 项重试中':busy?'后台运行中':'后台待命'
 $('#health').textContent=suspended
 $('.status').classList.toggle('off',idle||!!retry)
 const current=d.drawing[0]
 const held=d.holds||[],pendingChecks=held.filter(h=>!h.action).length
 const lines=[current?nameOf(current)+' · '+current.step:'',d.reviewing.length?'机审 '+d.reviewing.length+' 张':'',edits.length?'调词 '+edits.map(label).join('、'):''].filter(Boolean)
 $('#brief').innerHTML='<span class="dot"></span><span>'+(idle?'后台暂未连接':waiting?'自动加样已关闭，等待手动添加':lines.join('　·　')||'等待新任务')+'</span><b>查看进度 ›</b>'
 if(page!=='live')return
 $('#clock').textContent='更新于 '+ts(d.now)
 const w=Object.values(d.waiting).flat().length
 const mins=Math.ceil((d.now-d.rate.start)/60)
 const item=(title,n)=>'<div><small>'+title+'</small><strong>'+n+'</strong></div>'
 $('#figures').innerHTML=item('排队绘制',d.counts.queued||0)+item('待修订及修订中',w)+item('等待机审',d.counts.vision||0)+item('近 '+mins+' 分钟出图',d.rate.images)+item('其中表情',d.rate.expressions)
 const row=(r,step,start)=>openLink(r,'<div><strong>'+nameOf(r)+'</strong><p>'+esc(step)+(r.previous?' · 重绘':'')+'</p></div><time>'+dur(d.now-start)+'</time>','job')
 const lane=(title,rows,empty)=>'<article><h3>'+title+' <small>'+rows.length+'</small></h3>'+(rows.join('')||'<p>'+empty+'</p>')+'</article>'
 const tuneRows=d.tuning.map(t=>{
  const target=t.ids[0]||d.waiting[t.kind]?.[0]
  const change=t.calibration==='pick'?' · 复盘误拒':(t.calibration?' · 校准并改词':'')+' v'+t.v+' → v'+(t.v+1)
  const inner='<div><strong>'+esc(label(t))+change+'</strong><p>'+(t.error?'修订重试 · '+esc(t.error):t.ids.length?'综合 '+t.ids.length+' 条反馈':'独立验证重试')+'</p></div><time>'+dur(t.error?t.retry-d.now:d.now-t.started)+'</time>'
  return target?openLink({id:target},inner,'job'):'<div class="job">'+inner+'</div>'
 })
 for(const [k,ids] of Object.entries(d.waiting)){
  if(!d.tuning.some(t=>t.kind===k))tuneRows.push(openLink({id:ids[0]},'<div>'+esc(label({kind:k}))+' · '+ids.length+' 项</div><time>待修订</time>','job'))
 }
 $('#lanes').innerHTML=lane('图像生成',d.drawing.map(r=>row(r,r.step+(r.position?' · GPU 队列第 '+r.position+' 位':''),r.began)),'暂无生成任务')+
 lane('视觉评审',d.reviewing.map(r=>row(r,'对比'+(r.parent?'原图、锚点和表情':'原图和锚点'),r.seen)),'暂无机审任务')+lane('共享提示词修订',tuneRows,'暂无待修订项')
 $('#alerts').innerHTML=(pendingChecks?'<a class="back" href="#recheck">'+pendingChecks+' 组已暂停重绘，等待人工复核 ›</a>':'')+d.errors.map(r=>openLink(r,nameOf(r)+' · '+dur(r.retry-d.now)+' 后自动重试','job')).join('')
 $('#people').innerHTML='<h2>表情完成情况</h2><p>已放行 '+d.approved+' / '+d.people+' 张锚点。点击表情查看各次尝试。</p>'+d.anchors.map(a=>{
  const entries=Object.values(a.items)
  return '<div class="personline">'+openLink(a,'<strong>'+a.person+'</strong>　查看锚点 ›')+'<b>'+entries.filter(x=>x.state==='accepted').length+' / 15 已通过</b></div><div class="matrix">'+entries.map(r=>{
   const heldGroup=held.find(h=>h.parent===a.id&&h.kind===r.kind)
   if(heldGroup)return '<a href="'+(heldGroup.action?'#lessons':'#recheck/'+heldGroup.id)+'" class="unit vision"><b>'+label(r)+'</b><small>'+heldGroup.n+' 张 · '+(heldGroup.action?'校准中':'待复核')+'</small></a>'
   const editing=d.tuning.some(t=>t.kind===r.kind)
   const status=['rejected','failed'].includes(r.state)?(editing?'修订中':'待修订'):statusOf(r)
   return openLink(r,'<b>'+label(r)+'</b><small>v'+r.v+' · '+status+'</small>','unit '+r.state)
  }).join('')+'</div>'
 }).join('')
 $('#events').innerHTML=panel('最近评审',d.recent.map(r=>openLink(r,'<time>'+ts(r.judged)+'</time><span>'+nameOf(r)+'</span>'+badge(r),'job')).join(''))+
 panel('最近修订',d.edits.map(e=>'<div class="change"><b>'+label(e)+' v'+e.v+'</b>　'+ts(e.created)+'<p>'+esc(e.note)+'</p></div>').join(''))
}
function listHistory(){
 if(!data)return
 const q=$('#search').value.toLowerCase().trim(),k=$('#target').value,type=$('#source').value
 const filtered=records.filter(r=>(!k||k===r.kind)&&(!type||type===r.state)&&
  [r.person,label(r),r.reason,r.fix,tags[r.tag]].join(' ').toLowerCase().includes(q))
 const n=12,pages=Math.max(1,Math.ceil(filtered.length/n))
 recordPage=Math.min(pages-1,Math.max(0,recordPage))
 $('#total').textContent=filtered.length+' 条记录　'+(recordPage+1)+' / '+pages
 $('#older').disabled=recordPage>=pages-1;$('#newer').disabled=recordPage===0
 const rows=filtered.slice(n*recordPage,n*(recordPage+1))
 const key=JSON.stringify(rows.map(r=>[r.id,r.latest?.id,r.latest?.state,r.latest?.v,r.latest?.retry,r.active]))
 if(key===lastHistory)return
 lastHistory=key
 $('#records').innerHTML=rows.map(r=>openLink(r,'<img src="/trace/'+r.id+'/thumb" loading="lazy" alt="候选缩略图"><div><div class="line"><strong>'+nameOf(r)+'</strong>'+badge(r)+'</div><p>'+esc(r.reason)+'</p><small>'+(r.latest?'最新 v'+r.latest.v+' · '+statusOf(r.latest):'查看修订进度')+'　›</small></div>','record')).join('')||'<p>没有符合条件的拦截记录。</p>'
}
for(const q of ['#search','#target','#source'])$(q).oninput=()=>{recordPage=0;listHistory()}
$('#older').onclick=()=>{recordPage++;listHistory()}
$('#newer').onclick=()=>{recordPage--;listHistory()}
function diff(a,b){
 const x=a.split(/\s+/),y=b.split(/\s+/)
 const m=Array.from({length:x.length+1},()=>new Uint16Array(y.length+1))
 for(let i=x.length-1;i>=0;i--)for(let j=y.length-1;j>=0;j--)m[i][j]=x[i]===y[j]?m[i+1][j+1]+1:Math.max(m[i+1][j],m[i][j+1])
 const out=[]
 for(let i=0,j=0;i<x.length||j<y.length;){
  if(i<x.length&&x[i]===y[j]){out.push(esc(x[i++]));j++}
  else if(i<x.length&&(j===y.length||m[i+1][j]>=m[i][j+1]))out.push('<del>'+esc(x[i++])+'</del>')
  else out.push('<ins>'+esc(y[j++])+'</ins>')
 }
 return out.join(' ')
}
function drawTrace(d){
 const idx=d.chain.findIndex(r=>r.id===selected)
 if(idx<0)return
 const r=d.chain[idx],before=d.chain[idx-1],after=d.chain[idx+1]
 const failed=['failed','rejected'].includes(r.state)||r.tag==='inherited'
 const newer=d.chain.slice(idx+1)
 const left=failed?r:r.tag==='override'?null:before,right=failed?(newer.find(x=>x.id===compareTo)||after):r
 const t=live?.tuning.find(t=>t.kind===r.kind)
 const traceKey=JSON.stringify([selected,compareTo,d.recheck,d.chain.map(x=>[x.id,x.state,x.v,x.active,x.retry,x.edit]),d.related.map(x=>[x.id,x.state,x.v]),t?.started,t?.error])
 if(traceKey===traceStamp)return
 traceStamp=traceKey
 const compare=left&&right
 const shot=(z,title)=>figureOf(z,title+' · v'+z.v+' '+statusOf(z))
 const source=figureOf(r,'原始输入','input')
 const anchor=r.parent?figureOf(r,'当时的锚点 #'+r.parent,'anchor'):''
 const main=source+anchor+(left?shot(left,failed?'本次退回':'修改前'):'')+(right?shot(right,left?'修改后':'本次结果'):'')
 const current=left||r, newest=d.chain.at(-1)
 const controls=failed&&newer.length?'<div class="comparebar"><label>修改后 <select id="compareTo">'+newer.map(x=>'<option value="'+x.id+'" '+(x===right?'selected':'')+'>v'+x.v+' · '+statusOf(x)+(x.id===newest.id?'（最新）':'')+'</option>').join('')+'</select></label>'+openLink(newest,'查看最新 v'+newest.v+' · '+statusOf(newest)+' ›','back')+'</div>':''
 const note=right?.revision.note||''
 const amt=t?.error?'修订服务稍后自动重试':t?'正在修订共享提示词':live?.waiting[r.kind]?.includes(r.id)?'等待共享修订':'暂无后续版本'
 const extra=failed&&!right&&!d.recheck?'<p class="notice">'+amt+'，有新结果时此处自动更新。</p>':''
 const card=(title,txt)=>'<div><h3>'+title+'</h3><p>'+esc(txt)+'</p></div>'
 const text=current.reason||current.evidence||'等待评审'
 const inherited=current.tag==='inherited'||current.code==='inherited'
 const suggestion=current.fix||current.edit_note||(inherited&&current.parent?'问题来自锚点，先修订中性锚点，再重新走人工验收。':failed&&after?after.revision.note:'')||(left&&right?note:'')||(failed?'修订完成后将显示修改建议。':!current.code?'等待评审':'暂未发现需要修改的问题。')
 const revisions=compare?'<details class="compareText"><summary>对照共享 Prompt 变化　v'+left.v+' → v'+right.v+'</summary><p class="diff">'+diff(left.revision.prompt,right.revision.prompt)+'</p><h3>修改前判据</h3><p>'+esc(left.revision.criteria)+'</p><h3>修改后判据</h3><p>'+esc(right.revision.criteria)+'</p></details>':''
 const strip=(items,showLabel)=>items.map(x=>openLink(x,(x.code?'<img src="/trace/'+x.id+'/thumb" loading="lazy" alt="'+label(x)+'">':'<div class="placeholder">'+statusOf(x)+'</div>')+'<b>'+(showLabel?label(x)+' ':'')+'v'+x.v+'</b>'+badge(x),'snapshot'+(x.id===selected?' current':''))).join('')
 const editInfo=current.edit?'本条反馈已用于共享模板 v'+current.edit+'。':''
 const parentInfo=inherited&&current.parent?openLink({id:current.parent},'查看锚点修订链 ›','back'):''
 const anchorChange=compare&&left.parent!==right.parent?'锚点已更换为 #'+right.parent+'。':''
 const delta=compare&&right.previous===left.id&&right.comparison
 const target=compare&&right.rounds?right:current
 const rounds=target.rounds?'v'+target.v+' · 本组第 '+target.rounds+' 轮未通过'+(target.streak>=2?' · 同类问题连续 '+target.streak+' 轮':'')+(target===newest&&!d.recheck&&target.rounds<target.limit?' · 满 '+target.limit+' 轮转复核':''):''
 const change=delta?'前景明显变化约 '+delta.changed+'%'+(delta.similar?'，两图接近':'')+'。仅供对照，是否通过以评审为准。':''
 const notes=compare?'<div class="change"><h3>对比版本 · v'+right.v+'　'+statusOf(right)+'</h3><p>'+editInfo+anchorChange+(note===suggestion?'':esc(note))+'</p>'+(right.evidence?'<p>复审意见　'+esc(right.evidence)+'</p>':'')+(right.reason?'<p>退回记录　'+esc(right.reason)+'</p>':'')+'</div>':''
 const related=d.related.filter(x=>x.kind==='neutral'||x.parent===(r.parent||r.id))
 const expanded=$$('#trace details').map(n=>n.open)
 $('#trace').innerHTML='<a class="back" href="#issues">‹ 拦截详情</a><div class="traceTitle"><h1>'+nameOf(r)+'</h1>'+badge(r)+'</div>'+
 (r.tag==='override'?'<a class="rcInvite" href="#lessons">本图经人工复核放行。查看校准记录 ›</a>':'')+
 (d.recheck?'<a class="rcInvite" href="#recheck/'+d.recheck+'">这组正在等待你复核，查看全部版本并选择 ›</a>':'')+
 controls+'<div class="shots">'+main+'</div>'+extra+
 '<div class="panel notes"><div class="reasons">'+card(current.reason?(inherited?'锚点遗留问题':'人工退回原因'):'评审依据',text)+card('修改建议',suggestion)+'</div>'+parentInfo+
 (current.reason?'<p>当时的机器判断　'+esc(current.evidence)+'</p>':'')+
 (rounds||change?'<p>'+esc([rounds,change].filter(Boolean).join('　'))+'</p>':'')+notes+revisions+
 (r.ruling?'<p>当时采用的人工校准条款　'+esc(r.ruling)+'</p>':'')+
 '<details><summary>查看选中版本的完整提示词与评审条款</summary><p>'+esc(r.revision.prompt)+'</p><p>'+esc(r.revision.criteria)+'</p>'+
 (r.policy&&r.policy===data.expression_review?.version?'<p>'+esc(data.expression_review.rules)+'</p>':'')+'</details></div>'+
 panel('该图的版本链','<p>从左到右按生成顺序。点选任意版本，查看相邻结果。</p><div class="snapshots">'+strip(d.chain,false)+'</div>')+
 (related.length?panel('同一人物的关联图','<p>包含各版锚点和当前锚点衍生的其他表情。</p><div class="snapshots related">'+strip(related,true)+'</div>'):'')
 $$('#trace details').forEach((n,i)=>n.open=expanded[i]||false)
 if($('#compareTo'))$('#compareTo').onchange=e=>{compareTo=Number(e.target.value);drawTrace(d)}
}
async function loadActivity(){
 const token=++traceSeq,id=selected
 try{
  const [dash,detail]=await Promise.all([api('/live'),page==='issues'?api('/history'):id?api('/trace/'+id):null])
  if(token!==traceSeq)return
  live=dash;drawLive()
  if(page==='issues'){
   if($('#target').options.length===1)for(const [k,v] of Object.entries(data.labels))$('#target').add(new Option(v,k))
   records=detail;listHistory()
  }
  if(id&&selected===id)drawTrace(detail)
 }catch(e){$('#clock').textContent='连接重试中';if(token===traceSeq&&id&&!traceStamp)$('#trace').textContent='无法读取此记录。'}
}
changePage(location.hash.slice(1))
setInterval(()=>{if(data&&!document.hidden)loadActivity()},3000)
