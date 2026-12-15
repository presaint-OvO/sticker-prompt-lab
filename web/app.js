const $=q=>document.querySelector(q), $$=q=>[...document.querySelectorAll(q)]
const icons={left:'m15 5-7 7 7 7',right:'m9 5 7 7-7 7',check:'m5 12 4 4L19 6',cross:'m6 6 12 12M18 6 6 18',download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',file:'M6 3h8l5 5v13H6z M13 3v6h6M9 13h7m-7 4h5',layers:'m2 8 10-5 10 5-10 5zM2 12l10 5 10-5M2 16l10 5 10-5'}
$$('[data-icon]').forEach(n=>n.insertAdjacentHTML('afterbegin','<svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8"><path d="'+icons[n.dataset.icon]+'"/></svg>'))
const esc=v=>String(v??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const tags={tone:'肤色',hair:'发型',age:'年龄特征',accessory:'配饰',clothes:'服装',prop:'多余元素',anatomy:'五官结构',edge:'画面边缘',neutrality:'非中性',emotion:'情绪不准',symbol:'符号异常',inherited:'锚点遗留',other:'其他'}
const group={tune:'调试组',check:'验证组',feedback:'反馈组'}
tags.duplicate='重复图片'
let data,active,filter='all',page='review',kind='neutral',tag='',meta,queue=[],busy=false,stamp='',timer,seq=0
const drafts=new Map()
function notify(s){clearTimeout(timer);$('#toast').hidden=false;$('#toast').textContent=s;timer=setTimeout(()=>$('#toast').hidden=true,3500)}
async function api(url,body){
 const response=await fetch(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})
 const value=await response.json()
 if(!response.ok)throw Error(value.error||'请求未完成')
 return value
}
function media(r,part){return '/media/'+r.id+'/'+part}
function tab(all,selected){$$(all).forEach(b=>b.classList.toggle('on',b===selected))}
$$('[data-filter]').forEach(b=>b.onclick=()=>{filter=b.dataset.filter;tab('[data-filter]',b);if(data)paint()})
function drawTags(anchor){
 const options=anchor?['hair','tone','age','accessory','clothes','prop','anatomy','edge','neutrality']:['emotion','accessory','anatomy','symbol','edge','inherited']
 $('#tags').innerHTML=options.map(key=>'<button data-tag="'+key+'" class="'+(tag===key?'on':'')+'">'+tags[key]+'</button>').join('')
 $$('[data-tag]').forEach(b=>b.onclick=()=>{
  tag=tag===b.dataset.tag?'':b.dataset.tag
  tab('[data-tag]',tag?b:null)
  $('#reason').focus()
 })
}
function left(useAnchor){
 $('#left').src=media(active,useAnchor?'anchor':'input')
 tab('figcaption button',useAnchor?$('#anchor'):$('#original'))
}
$('#original').onclick=()=>left(false)
$('#anchor').onclick=()=>left(true)
function choose(r){
 const changed=active?.id!==r?.id
 if(changed&&active)drafts.set(active.id,{tag,text:$('#reason').value})
 active=r
 $('#work').hidden=!r;$('#empty').hidden=!!r
 const i=queue.indexOf(r)
 $('#position').textContent=queue.length?(i+1)+' / '+queue.length:'0 / 0'
 $('#prev').disabled=i<=0;$('#next').disabled=i>=queue.length-1
 const nextStamp=queue.map(x=>x.id).join(',')
 if(nextStamp!==stamp){
  $('#strip').innerHTML=queue.map(x=>'<button data-id="'+x.id+'"><img loading="lazy" src="'+media(x,'result')+'" alt=""><span>'+x.person+'<small>'+x.label+' · v'+x.v+'</small></span></button>').join('')
  $$('[data-id]').forEach(b=>b.onclick=()=>choose(queue.find(x=>x.id===+b.dataset.id)))
  stamp=nextStamp
 }
 if(!r)return
 const pick=$('[data-id="'+r.id+'"]')
 tab('[data-id]',pick)
 if(!changed)return
 if(pick)$('#strip').scrollLeft=pick.offsetLeft-$('#strip').offsetLeft-12
 const draft=drafts.get(r.id)
 tag=draft?.tag||'';$('#reason').value=draft?.text||''
 const anchor=r.kind==='neutral'
 $('#sample').textContent=r.person
 $('#version').textContent=(anchor?'锚点':'表情')+' v'+r.v
 $('#save').href=media(r,'pair')
 $('#lineage').href='#trace/'+r.id
 $('#anchor').hidden=anchor;left(false)
 $('#right').src=media(r,'result');$('#output').textContent=anchor?'中性锚点':'表情 · '+r.label
 $('#type').textContent=group[r.cohort]
 $('#question').textContent=anchor?'这张锚点可以使用吗？':'「'+r.label+'」表达准确吗？'
 $('#hint').textContent=anchor?'核对人物特征、衣着和画面完整性。通过后，将用这张锚点生成 15 种表情。':'核对情绪和人物一致性。若问题来自已放行的锚点，请选「锚点遗留」退回整组。'
 $('#evidence').textContent=r.evidence
 $('details').open=false
 drawTags(anchor)
 $('#author').textContent='';meta=null
 api(media(r,'meta')).then(m=>{
  if(r.id!==active?.id)return
  meta=m
  $('#author').innerHTML='原图 © '+esc(m.credit)+'　<a href="https://creativecommons.org/licenses/by/2.0/" target="_blank" rel="noreferrer">CC BY 2.0</a>'
 }).catch(()=>notify('读取生成记录失败'))
}
function move(delta){const next=queue[queue.indexOf(active)+delta];if(next)choose(next)}
$('#prev').onclick=()=>move(-1);$('#next').onclick=()=>move(1)
function popup(title,text,src){
 $('#dt').textContent=title
 const content=$('#content');content.className='prose';content.textContent=text
 if(src){let img=new Image();img.src=src;content.append(img)}
 $('#dialog').showModal()
}
$('.dhead button').onclick=()=>$('#dialog').close()
$$('.zoom').forEach(b=>b.onclick=()=>popup(active.person+' · '+b.ariaLabel,'',b.querySelector('img').src))
$('#recipe').onclick=()=>{if(meta)popup(active.person+' · '+active.label+' v'+active.v,(meta.appearance?'固定外观描述\n'+meta.appearance.description+'\n\n':'')+'实际生成提示词\n'+meta.prompt+'\n\n生成图 SHA-256\n'+meta.sha+'\n\n照片来源\n'+meta.credit+' · '+meta.url)}
function table(headers,rows,links=[]){
 const cell=(x,i,j)=>j===0&&links[i]?.id?openLink(links[i],esc(x)+' ›','back'):esc(x)
 return '<table><thead><tr>'+headers.map(x=>'<th>'+x+'</th>').join('')+'</tr></thead><tbody>'+rows.map((row,i)=>'<tr>'+row.map((x,j)=>'<td class="'+(String(x).length>25?'wrap':'')+'">'+cell(x,i,j)+'</td>').join('')+'</tr>').join('')+'</tbody></table>'
}
function panel(title,body){return '<div class="panel"><h2>'+esc(title)+'</h2>'+body+'</div>'}
function stats(){
 const label=r=>data.labels[r.kind]+' v'+r.v
 const rate=(n,d)=>d?n+' / '+d+'  ('+Math.round(100*n/d)+'%)':'—'
 $('#progress').innerHTML=panel('各版本通过率','<p>本轮 '+data.samples.inputs+' 个样本，历史累计 '+data.people+' 张输入图。表情和重绘不重复计入样本。机器通过率按已评审图片计算，人工通过率只计已判定项。验证组的机器意见不用于改写模板。</p><p>'+esc(data.info.tuner||'正在收集评审结果')+'</p>'+table(['目标','分组','机审进度','机器通过','人工通过'],data.stats.map(r=>[label(r),group[r.cohort],r.judged+' / '+r.total,rate(r.ok,r.judged),rate(r.accepted,r.accepted+r.rejected)])))+
 panel('最近人审',data.history.length?table(['样本','目标','结果','反馈'],data.history.map(r=>[r.person,label(r),r.tag==='inherited'?'锚点遗留':r.state==='accepted'?'通过':'退回',r.reason||'—']),data.history):'<p>还没有人工判定。</p>')+
 panel('机器拦截记录','<p><a href="#issues" class="back">查看全部拦截图和修改记录 ›</a></p>'+table(['样本','目标','分类','观察依据','修改建议'],data.failures.map(r=>[r.person,label(r),tags[r.code]||'待核实',r.evidence,r.fix]),data.failures))
}
function library(){
 $('#kinds').innerHTML=Object.entries(data.labels).map(([k,v])=>'<button data-kind="'+k+'" class="'+(k===kind?'on':'')+'">'+v+'</button>').join('')
 $$('[data-kind]').forEach(x=>x.onclick=()=>{kind=x.dataset.kind;library()})
 const profile=data.expression_review,rule=profile?.targets[kind]
 const expanded=$('#versions details')?.open
 const activeRule=rule?panel(data.labels[kind]+' · 现行评审标准',
  '<p>小嘴简洁，口周干净。主体和每个独立符号都有完整贴纸白边。眉形、符号对齐和数量可自然变化。</p>'+
  '<p class="calibrated">'+esc(rule.criteria)+'</p>'+(rule.calibration?'<p>近期人工校准　'+esc(rule.calibration)+'</p>':'')+
  '<details><summary>查看完整表情评审规范</summary><p>'+esc(profile.rules)+'</p></details>'):''
 $('#versions').innerHTML=activeRule+data.versions.filter(v=>v.kind===kind).map(v=>panel(data.labels[kind]+'  v'+v.v,'<p>'+esc(v.note)+'</p><div class="prose" lang="en">'+esc(v.prompt)+'</div><p>'+(rule&&v.policy!==profile.version?'历史判据（已替换）':'版本评审要点')+'　'+esc(v.criteria)+'</p><small>SHA-256　'+v.prompt_sha.slice(0,16)+'</small>')).join('')
 if(expanded&&rule)$('#versions details').open=true
}
function paint(){
 $('#number').textContent=data.queue.length
 if(typeof paintChecks==='function')paintChecks()
 const c=data.counts,gen=(c.queued||0)+(c.drawing||0),vision=(c.vision||0)+(c.reviewing||0)
 const live=data.now-Number(data.info.heartbeat||0)<35
 $('.status').classList.toggle('off',!live||!!data.errors)
 const waiting=data.info.paused==='1'||!data.samples.inputs
 $('#health').textContent=!live?'后台未连接':waiting?'等待添加输入图':data.errors?data.errors+' 项等待重试':gen+vision?'后台运行中':'后台待命'
 $('#sampleCount').textContent='本轮 '+data.samples.inputs+' 个样本　·　已放行 '+data.samples.approved+' 张锚点'
 $('#empty h2').textContent=waiting?'等待添加输入图':'当前暂无待验收图片'
 $('#empty p').textContent=waiting?'点击上方按钮，从素材库添加一张新照片。系统不会自动添加下一张。':'通过机器评审的对比图会出现在这里。'
 $$('[data-add]').forEach(b=>b.disabled=adding)
 $('#pipeline').innerHTML=['排队|'+(c.queued||0),'生成|'+(c.drawing||0),'机审|'+(c.reviewing||0),'待验收|'+data.queue.length].map(x=>'<span>'+x.split('|')[0]+'<b>'+x.split('|')[1]+'</b></span>').join('<i>›</i>')
 const pools={all:data.queue,anchor:data.queue.filter(x=>!x.parent),expression:data.queue.filter(x=>x.parent)}
 $$('[data-filter]').forEach((b,i)=>b.innerHTML=['全部','锚点','表情'][i]+' <em>'+pools[b.dataset.filter].length+'</em>')
 queue=pools[filter]
 choose(queue.find(r=>r.id===active?.id)||queue[0])
 if(page==='stats')stats()
 if(page==='library')library()
}
async function refresh(){
 const k=++seq
 try{const value=await api('/state');if(k===seq){const initial=!data;data=value;paint();if(initial&&typeof loadActivity==='function')loadActivity()}}
 catch(e){$('#health').textContent='连接中断，正在重试';$('.status').classList.add('off')}
}
async function decide(action){
 if(!active||busy)return
 const r=active,reason=$('#reason').value.trim()
 if(action==='reject'&&!reason){notify('请写明具体问题，帮助调整通用规则');$('#reason').focus();return}
 if(action==='reject'&&tag==='inherited'&&!confirm('退回这张锚点，并停止该锚点下其余表情的验收？'))return
 busy=true;seq++;$('#accept').disabled=$('#reject').disabled=true
 try{
  await api('/decision',{id:r.id,sha:r.sha,action,tag:tag||'other',reason})
  notify(action==='pass'?r.parent?'该表情已通过':'锚点已通过，15 个表情已入队':'退回理由已保存，将用于修订通用模板')
 }catch(e){notify(e.message)}
 finally{await refresh();busy=false;$('#accept').disabled=$('#reject').disabled=false}
}
$('#accept').onclick=()=>decide('pass');$('#reject').onclick=()=>decide('reject')
let adding=false
$$('[data-add]').forEach(b=>b.onclick=async()=>{
 if(adding||!data)return
 adding=true
 $$('[data-add]').forEach(btn=>btn.disabled=true)
 try{
  const r=await api('/expand',{expected:data.samples.inputs})
  notify(r.added?'已添加 '+r.person+'，锚点已入队':'暂无未使用且已完成外观描述的输入图')
  if(r.added&&page==='review'){filter='all';tab('[data-filter]',$('[data-filter="all"]'))}
 }catch(e){notify(e.message)}
 finally{await refresh();adding=false;$$('[data-add]').forEach(btn=>btn.disabled=false)}
})
document.addEventListener('keydown',e=>{if(page==='review'&&!$('#dialog').open&&e.target.tagName!=='TEXTAREA'&&!busy){if(e.key==='ArrowLeft')move(-1);if(e.key==='ArrowRight')move(1)}})
refresh();setInterval(()=>{if(!busy&&!document.hidden)refresh()},5000)
