// A group keeps its identity across automatic refreshes. Only explicit votes submit.
const caseDrafts=new Map()
let rcId=0,rcPageKey='',rcShown=0,rcSaving=false,rcFilter='',rcEpoch=0
let logKey='',loadingLog=false
function openCheck(id){
 rcId=id
 if(id&&$('#rcFilter').value!==rcFilter)rcFilter=$('#rcFilter').value
 rcPageKey=''
}
function rcChoice(r){return esc(r.person)+' · '+esc(data.labels[r.kind])}
function rcLabel(t){return t.cause==='uncertain'?'机审不确定':'多轮未通过'}
function goCheck(id){location.hash='recheck/'+id}
function paintChecks(){
 const open=(data.rechecks||[]).filter(r=>!r.action)
 $('#rcCount').textContent=open.length
 $('#rcInvite').hidden=!open.length
 $('#rcInvite').textContent='另有 '+open.length+' 组等你复核，可直接放行历史版本　›'
 if(page==='lessons'){drawLessons();return}
 if(page!=='recheck'||rcSaving)return
 const keep=t=>!rcFilter||t.cause===rcFilter||(rcFilter==='neutral'&&!t.parent)||(rcFilter==='expression'&&t.parent)
 if(open.some(t=>t.id===rcId&&!keep(t)))rcFilter=$('#rcFilter').value=''
 const list=open.filter(keep)
 const index=Math.max(0,list.findIndex(t=>t.id===rcId)),current=list[index]
 rcId=current?.id||0
 const pageKey=JSON.stringify([list.map(x=>x.id),rcId,rcFilter])
 if(rcPageKey!==pageKey){
  rcPageKey=pageKey
  $('#rcGroup').innerHTML=list.map(t=>'<option value="'+t.id+'">'+rcChoice(t)+'　'+t.n+' 张 · '+rcLabel(t)+'</option>').join('')
  $('#rcGroup').value=rcId
  $('#rcStep').textContent=(list.length?index+1:0)+' / '+list.length
  $('#rcPrev').disabled=index===0
  $('#rcNext').disabled=index>=list.length-1
  $('#rcPrev').onclick=()=>goCheck(list[index-1].id)
  $('#rcNext').onclick=()=>goCheck(list[index+1].id)
 }
 if(!rcId){
  rcShown=0;rcEpoch++
  $('#rcBody').innerHTML='<div class="panel"><h2>'+(open.length?'这个范围暂无待复核图片':'暂时没有待复核图片')+'</h2><p>其他任务仍按队列推进。可在校准记录里查看你的反馈如何生效。</p></div>'
  return
 }
 if(rcShown===rcId)return
 rcShown=rcId
 const epoch=++rcEpoch
 $('#rcBody').innerHTML='<p>正在读取历史图片…</p>'
 api('/recheck/'+rcId).then(d=>{
  if(epoch===rcEpoch&&rcId===d.ticket.id)drawCheck(d)
 }).catch(()=>{if(epoch===rcEpoch){rcShown=0;$('#rcBody').textContent='本组已更新，正在同步…'}})
}
$('#rcFilter').onchange=e=>{
 rcFilter=e.target.value;rcId=0;rcPageKey=''
 history.replaceState(null,'','#recheck')
 paintChecks()
}
$('#rcGroup').onchange=e=>goCheck(Number(e.target.value))
function drawCheck({ticket:t,items,last,start}){
 items.sort((a,b)=>(a.judged-b.judged)||(a.id-b.id))
 const priorCount=items.filter(r=>r.id<start).length
 const f=caseDrafts.get(t.id)||{pick:null,writing:false,text:''}
 caseDrafts.set(t.id,f)
 const candidate=(r,i)=>{
  const issue=r.state==='rejected'?'人工退回':r.code==='uncertain'?'机审不确定':tags[r.code]||'机器拦截'
  const old=r.id<start
  return '<article class="take" data-take="'+r.id+'">'+
   '<label><span><input type="radio" name="take" value="'+r.id+'" aria-label="选择 v'+r.v+'">v'+r.v+'<small>'+(old?'上轮':'第 '+(i+1-priorCount)+' 轮')+'</small></span>'+
   '<img src="/trace/'+r.id+'/result" alt="'+esc(data.labels[t.kind])+' v'+r.v+'" loading="lazy"></label>'+
   '<div class="takehead"><span class="flag '+(r.code==='uncertain'?'vision':'failed')+'">'+esc(issue)+'</span><button class="back" data-enlarge="'+r.id+'">放大</button></div>'+
   (r.reason?'<p class="reason">人工意见　'+esc(r.reason)+'</p>':'')+
   '<p>'+esc(r.evidence)+'</p>'+
  (r.fix?'<details'+(r.policy?' open':'')+'><summary>当时的修改建议</summary><p>'+esc(r.fix)+'</p></details>':'')+
   openLink(r,'提示词与版本链 ›','back')+'</article>'
 }
 const ref=figureOf({id:t.tip},'原始输入','input')+(t.parent?figureOf({id:t.tip},'已放行锚点','anchor'):'')
 $('#rcBody').innerHTML='<div class="rcLayout"><div class="refs"><h2>'+rcChoice(t)+'</h2><p>'+rcLabel(t)+' · '+items.length+' 张</p>'+
  '<div class="refpair">'+ref+'</div>'+
  (last?'<p class="rcLast">上轮方向　'+esc(last.direction)+'</p>':'')+
  '<p class="rcHelp">点击图片选中版本。'+(t.parent?'只放行当前表情。':'放行后从所选版本生成 15 种表情。')+'其他组将继续生成。</p></div>'+
  '<div class="takes">'+items.map(candidate).join('')+'</div></div>'+
  '<div class="rcBar"><div id="rcForm" hidden><label for="rcText">这组应该往哪个方向改？</label>'+
  '<textarea id="rcText" rows="3" maxlength="800" placeholder="写明最重要的问题、希望怎么改，以及哪些差异可以接受…"></textarea></div>'+
  '<div class="rcActions"><span id="rcStatus"></span><button id="rcAlt" class="action"></button><button id="rcSubmit" class="action"></button></div></div>'
 const sync=()=>{
  const pick=items.find(x=>x.id===f.pick)
  $$('.take').forEach(n=>{
   const selected=!f.writing&&+n.dataset.take===f.pick
   n.classList.toggle('chosen',selected);n.querySelector('input').checked=selected
  })
  $('#rcForm').hidden=!f.writing
  $('#rcStatus').textContent=f.writing?'更新评审规则和共享提示词后重绘':pick?'已选 v'+pick.v+'　·　放行后复盘机审依据':'请先选择一张图'
  $('#rcAlt').textContent=f.writing?'返回选图':'都不合适'
  $('#rcSubmit').textContent=f.writing?'提交修改方向':pick?'放行 v'+pick.v:'放行所选图'
  $('#rcSubmit').disabled=rcSaving||(f.writing?!f.text.trim():!pick)
  $('#rcAlt').disabled=rcSaving
 }
 $$('.take input').forEach(n=>n.onchange=()=>{f.pick=Number(n.value);f.writing=false;sync()})
 $$('[data-enlarge]').forEach(btn=>btn.onclick=()=>{
  const r=items.find(r=>r.id===+btn.dataset.enlarge)
  popup(t.person+' · '+data.labels[t.kind]+' v'+r.v,'','/trace/'+r.id+'/result')
 })
 $('#rcText').value=f.text
 $('#rcText').oninput=e=>{f.text=e.target.value;sync()}
 $('#rcAlt').onclick=()=>{f.writing=!f.writing;sync();if(f.writing)$('#rcText').focus({preventScroll:true})}
 $('#rcSubmit').onclick=async()=>{
  if(rcSaving||t.id!==rcId)return
  const pick=f.writing?null:items.find(r=>r.id===f.pick)
  if(!pick&&!f.writing)return
  if(pick?.state==='rejected'&&!confirm('这张图曾经被你退回，确定改为放行 v'+pick.v+' 吗？'))return
  const action=pick?'pick':'guide'
  rcSaving=true;sync()
  try{
   await api('/recheck',{id:t.id,action,choice:pick?.id,sha:pick?.sha,direction:pick?'':f.text.trim()})
   notify(pick?'已放行 v'+pick.v+(t.parent?'，正在复盘机审依据':'，15 个表情已入队'):'修改方向已保存，校准后将重新绘制')
   caseDrafts.delete(t.id)
   data.rechecks=data.rechecks.filter(x=>x.id!==t.id)
   if(page==='recheck'&&t.id===rcId){
    history.replaceState(null,'','#recheck')
    rcId=0;rcShown=0;window.scrollTo(0,0)
   }
  }catch(e){notify(e.message)}
  finally{rcSaving=false;if(t.id===rcId)sync();paintChecks();await refresh()}
 }
 sync()
}
async function drawLessons(){
 if(loadingLog)return
 loadingLog=true
 try{
  const rows=await api('/rechecks'),stamp=JSON.stringify(rows)
  if(stamp===logKey)return
  logKey=stamp
  $('#lessonBody').innerHTML=rows.map(r=>{
   const pick=r.action==='pick'
   return panel(rcChoice(r)+'　'+(pick?'人工放行 v'+r.v:'整组重改'),
    '<div class="lesson"><a href="#trace/'+(r.choice||r.tip)+'"><img src="/trace/'+(r.choice||r.tip)+'/thumb" alt="查看版本链"></a><div>'+
    (r.direction?'<p><b>修改方向　</b>'+esc(r.direction)+'</p>':'')+
    '<p><b>'+(pick?'当时机审':'最近机审')+'　</b>'+esc(r.evidence)+'</p>'+
    (r.applied?'<p><b>复盘　</b>'+esc(r.diagnosis)+'</p><p class="calibrated"><b>'+(r.kind!=='neutral'&&data.expression_review&&r.policy!==data.expression_review.version?'历史校准（已合并到现行标准）':'当时的校准条款')+'　</b>'+esc(r.rule)+'</p>'+
     (r.new_v?'<p>已发布共享提示词 v'+r.new_v+'，重绘已入队。</p>':'<p>仅校准评审，保留已选的图片。</p>'):'<p class="calibrated">反馈已保存，正在等待校准完成。</p>')+
    '</div></div>')
  }).join('')||'<div class="panel">提交复核后，可在这里对照原判、人工反馈与校准后的评审条款。</div>'
 }catch(e){notify(e.message)}
 finally{loadingLog=false}
}
