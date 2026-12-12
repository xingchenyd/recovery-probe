let data=JSON.parse(document.getElementById('data').textContent);
const el=id=>document.getElementById(id), esc=v=>String(v??'').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]));
const getCase=id=>data.scenarios.find(x=>x.id===id), getPolicy=id=>data.strategies.find(x=>x.id===id);
let scenario='staff_other',strategy='fields',tab='trace';
function getRow(c,s){return data.results.find(x=>x.scenario===c&&x.strategy===s)}
const tone=r=>r.passed?'':r.review?'hold':'fail';
const verdict=r=>r.passed?'通过':r.review?'人工':'未通过';
const badge=r=>'<span class="badge '+tone(r)+'">'+verdict(r)+'</span>';
function stage(label,title,foot,bad=false){return '<div class="stage '+(bad?'problem':'')+'"><small>'+esc(label)+'</small><b>'+esc(title)+'</b><span>'+esc(foot)+'</span></div>'}
const arrow='<div class="arrow">→</div>';
const json=v=>esc(JSON.stringify(v,null,2));
const line=(a,b)=>'<div class="line"><span>'+esc(a)+'</span><b>'+esc(b)+'</b></div>';
const detail=(label,value)=>'<details><summary>'+label+'</summary><pre>'+json(value)+'</pre></details>';
const table=(head,body,cls='')=>'<div class="overflow"><table class="'+cls+'"><thead><tr>'+head.map(h=>'<th>'+esc(h)+'</th>').join('')+'</tr></thead><tbody>'+body.map(row=>'<tr>'+row.map((cell,i)=>cls==='tr-pairs'||cls==='tr-details'?'<td data-title="'+esc(head[i])+'"><div>'+cell+'</div></td>':'<td>'+cell+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
const labels={reuse:'复用',write:'写入',review:'转人工',stop:'停止',run:'执行',cancel:'已撤销',skip:'跳过'};
function message(value=''){el('note').hidden=!value;el('note').textContent=value}
function saveJSON(payload,name){
  const a=document.createElement('a'),url=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)],{type:'application/json'}));
  a.href=url;a.download=name+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),5000)
}
async function post(path,body={}){
  const response=await fetch('/api/'+path,{method:'POST',headers:{'Content-Type':'application/json','X-Experiment':'local'},body:JSON.stringify(body)});
  const payload=await response.json();if(!response.ok)throw Error(payload.error||'运行失败');return payload
}
const introText=document.querySelector('.intro p').textContent;
function draw(){
  const n=data.scenarios.length,m=data.strategies.length;
  el('stats').innerHTML=[[n,'测试场景'],[m,'对照策略'],[data.results.length,'独立重放']].map(([x,k])=>'<div><b>'+x+'</b><small>'+k+'</small></div>').join('');
  el('howmany').textContent=String(n).padStart(2,'0');
  for(const name of ['trace','matrix','custom','transfer','field'])el(name).hidden=name!==tab;
  document.querySelector('.intro p').textContent=tab==='field'
    ? '换一个 Agent 接手，比较有限工具预算下的决策质量。' : tab==='transfer'
    ? '查看改约与报名两类任务中，补充回执后哪些决策发生变化。' : introText;
  const frozen=tab==='field'?fieldView:tab==='transfer'?transferView:null;
  document.querySelector('footer').hidden=Boolean(frozen);
  el('download').hidden=Boolean(frozen&&!frozen.available);
  el('mode').textContent=frozen?'冻结结果':live?'本地运行':'离线报告';
  document.querySelectorAll('[data-tab]').forEach(b=>{b.classList.toggle('on',b.dataset.tab===tab);b.setAttribute('aria-pressed',b.dataset.tab===tab)});
  if(frozen){frozen.draw();return}
  if(tab==='matrix'){drawMatrix();return}
  if(tab==='custom'){drawCustom();return}
  const r=getRow(scenario,strategy),s=getCase(scenario);
  const previousScroll=el('cases').scrollLeft;
  el('cases').innerHTML=data.scenarios.map((c,i)=>{
    const cr=getRow(c.id,strategy);return '<button data-case="'+c.id+'" aria-pressed="'+(scenario===c.id)+'" class="case '+(scenario===c.id?'on':'')+'"><em>'+String(i+1).padStart(2,'0')+'</em>'+esc(c.label)+'<i class="mini '+tone(cr)+'" title="'+verdict(cr)+'"></i></button>'
  }).join('');
  el('cases').scrollLeft=previousScroll;
  el('description').innerHTML='<div class="row"><h2>'+esc(s.label)+'</h2><span class="tag">'+esc(s.id)+'</span></div><p>'+esc(s.description)+'</p>';
  el('policies').innerHTML=data.strategies.map(p=>'<button data-policy="'+p.id+'" aria-pressed="'+(strategy===p.id)+'" class="'+(strategy===p.id?'on':'')+'">'+esc(p.label)+'</button>').join('');
  el('result').innerHTML=trace(r);
}
function drawMatrix(){
  const totals=table(['策略','自动通过',...columns.map(c=>c[1])],data.summary.map(t=>['<b>'+esc(getPolicy(t.strategy).label)+'</b>',t.passed+' / '+t.total,...columns.map(c=>t[c[0]])]));
  const grid=table(['场景',...data.strategies.map(s=>s.label)],data.scenarios.map(s=>[esc(s.label),...data.strategies.map(p=>{
    const r=getRow(s.id,p.id);
    return '<button data-pair="'+s.id+'|'+p.id+'" class="badge '+tone(r)+'">'+verdict(r)+'</button>'
  })]),'matrix');
  el('matrix').innerHTML='<h2>策略对照</h2><p>'+explain+'</p>'+totals+'<h3 class="section">逐场景验收</h3><p class="hint">点任一结果，查看当时的执行轨迹和验收依据。</p>'+grid
}
document.addEventListener('click',e=>{
  const b=e.target.closest('button');if(!b)return;
  const d=b.dataset;
  if(d.tab)tab=d.tab;
  else if(d.case)scenario=d.case;
  else if(d.policy)strategy=d.policy;
  else if(d.pair){[scenario,strategy]=d.pair.split('|');tab='trace';window.scrollTo(0,0)}
  else return;
  message();draw();
  if(d.pair)el('cases').querySelector('.on').scrollIntoView({block:'nearest',inline:'center'})
});
el('download').onclick=()=>tab==='field'?fieldView.download('recovery-probe-field'):tab==='transfer'?transferView.download('recovery-transfer'):saveJSON(data,'recovery-results');
el('rerun').hidden=!live;
el('rerun').onclick=async()=>{
  const b=el('rerun');b.disabled=true;message('正在重跑本地无模型实验…');
  try{data=await post('run');draw();message('本地重跑完成，共 '+data.results.length+' 组。跨域验证和自主取证保持原有冻结结果。')}
  catch(e){message('重跑失败 · '+e.message)}finally{b.disabled=false}
};
const columns=[['duplicate','重复写入'],['missed','漏办'],['merged','误合并'],['review','转人工'],['write_attempt','重试请求']];
const explain='各策略使用同一批初始状态。最后两种由接收端按申请编号原子去重。人工待核实单独计数，误合并可能同时造成漏办。';
const ack={committed:'已提交',confirmed_absent:'确认未提交',in_flight:'仍在投递',null:'不可查询'};
const actors={agent:'原始请求',recovery:'恢复时写入',staff:'人工操作',redelivery:'在途投递'};
function trace(r){
  const v=r.view,policy=getPolicy(r.strategy),rows=r.rows;
  const info='receipt' in v?ack[v.receipt]:'matches' in v?'命中 '+v.matches.length+' 条':v.intent==='withdrawn'?'申请撤回':'未查回执';
  const parts=[stage('01  初次请求','响应超时','SSD · 申请 A'),stage('02  恢复查询',info,policy.label),
    stage('03  决策',labels[r.action],r.replayed?'接收端复用原记录':policy.receiver),
    stage('04  最终预留','A × '+r.count_a+'  /  B × '+r.count_b,r.review?'等待复核':r.passed?'符合目标':'偏离目标',!r.passed&&!r.review)];
  return '<div class="board"><div class="row"><span>库存预留 · 恢复过程</span><b>SQLITE / EXIT '+r.exit_code+'</b></div><div class="flow">'+parts.join(arrow)+'</div><div class="outcome">'+badge(r)+esc(r.reason)+'</div></div>'+
    '<div class="section facts"><div><h3>业务记录 <span class="faint">独立回读</span></h3>'+
    (rows.length?table(['申请','来源','数量'],rows.map(row=>['<b>'+esc(row.operation_id)+'</b>',actors[row.actor],row.qty+' 件'])):'<div class="tile muted">当前没有预留记录</div>')+
    '</div><div><h3>执行事件</h3>'+r.events.map((event,i)=>line('0'+(i+1),event)).join('')+'</div></div>'+
    '<p class="hint">'+esc(policy.description)+'。A 为当前申请，B 为另一笔合法申请。</p>'+detail('查看决策时可见的数据',v)+detail('查看完整评分记录',r)
}
const fields={receipt:'业务回执',matched_operations:'申请编号列表',in_flight:'在途状态'};
function drawCustom(){
  el('custom').innerHTML='<h2>找出无法区分的业务请求</h2><p>两次恢复时看见的数据一样，正确动作却不同。切换下方字段，检查哪些冲突可以排除。</p><div id="analysis"></div>'+
    (live?'<details id="import"><summary>分析自己的观测 JSON</summary><p>支持 1 到 100 条记录，默认已加载本次样本。缺失字段以 null 表示。</p><textarea id="records" aria-label="观测记录"></textarea><button class="main" id="analyze">分析记录</button> <span id="import-status" role="status"></span></details>':'<p class="hint">通过本地服务运行时可直接粘贴自己的 JSON 观测集。</p>');
  showAnalysis(data);if(!live)return;
  el('records').value=JSON.stringify(data.observations,null,2);
  el('analyze').onclick=async()=>{try{
    const payload=await post('custom',{records:JSON.parse(el('records').value)});showAnalysis(payload);
    el('import-status').textContent='分析完成';el('import').open=false;el('custom').scrollIntoView({block:'start'})
  }catch(e){el('import-status').textContent=e.message}}
}
function showAnalysis(report){
  const a=report.diagnosis,keys=Object.keys(a.field_coverage),name=k=>Object.hasOwn(fields,k)?fields[k]:k,fmt=k=>data===report?getCase(k).label:k;
  el('analysis').innerHTML='<div id="opts" class="choices">'+keys.map((k,i)=>'<label class="chip"><input type="checkbox" value="'+i+'" '+(a.minimum_fields.includes(k)?'checked':'')+'>'+esc(name(k))+'</label>').join('')+
    '<button id="clear">清空</button><button id="best">最低成本组合</button></div><div id="pairs"></div><div class="section"><button id="exportdiag">导出诊断</button></div>';
  const inputs=[...el('opts').querySelectorAll('input')];
  function refresh(){
    const chosen=inputs.filter(c=>c.checked).map(c=>keys[Number(c.value)]);
    let solved=0;
    const list=a.conflicts.map(pair=>{
      const evidence=pair.separators.filter(k=>chosen.includes(k));if(evidence.length)solved++;
      return [esc(fmt(pair.left))+' / '+esc(fmt(pair.right)),pair.expected.map(k=>esc(Object.hasOwn(labels,k)?labels[k]:k)).join(' / '),
        evidence.length?'<span class="badge">'+esc(evidence.map(name).join('、'))+'</span>':'<span class="badge '+(pair.separators.length?'hold':'fail')+'">'+(pair.separators.length?'未选相关字段':'证据不足')+'</span>']
    });
    el('pairs').innerHTML='<h3>已区分 '+solved+' / '+a.pair_count+' 对 · 仍有 '+a.unresolved+' 对缺少可用证据</h3><p class="hint">'+(a.pair_count?'按双方均有取值且数值不同判定。诊断只覆盖所给样本，不能单独解决查询后发生的并发写。':'没有可以检验的冲突，请检查观测是否含有唯一追踪号。')+'</p>'+table(['相同观测的两个场景','非原子写入的参考动作','区分依据'],list.slice(0,100))+(list.length>100?'<p>仅展示前 100 对，导出可查看全部。</p>':'')
  }
  inputs.forEach(c=>c.onchange=refresh);
  el('clear').onclick=()=>{inputs.forEach(c=>c.checked=false);refresh()};
  el('best').onclick=()=>{inputs.forEach(c=>c.checked=a.minimum_fields.includes(keys[+c.value]));refresh()};
  el('exportdiag').onclick=()=>saveJSON(a,'diagnosis');refresh()
}
draw();
