// Each row belongs to a model/runtime pairing, even when its policy uses no LLM.
const fieldView=(()=>{
  const report=JSON.parse(document.getElementById('field-data').textContent);
  const arms={
    rule:'固定规则交接与接手',
    sender:'模型交接，规则接手',
    matched:'模型取证，规则决策',
    agent:'跨 Agent 自主接手'
  };
  const domains={library:'馆际借阅',bikeshare:'共享单车派工',catalog:'展览图录',podcast:'播客剪辑'};
  const actions={write:'写入',reuse:'复用',review:'人工复核',stop:'停止',patch:'局部修补',
    rebuild:'重新生成',cancel:'取消',ask:'请求澄清'};
  const string=v=>typeof v==='string'&&v.length>0;
  const array=v=>Array.isArray(v)?v:[];
  const cases=new Map(array(report?.cases).filter(c=>string(c?.id)).map(c=>[c.id,c]));
  const rows=array(report?.results).filter(r=>r&&Object.hasOwn(arms,r.arm)&&
    ['id','domain','model','runtime'].every(k=>string(r[k]))&&typeof r.passed==='boolean'&&
    Array.isArray(r.notes)&&Array.isArray(r.tools)&&r.tools.every(t=>string(t?.name)));
  const calls=array(report?.calls).filter(c=>c&&typeof c==='object');
  const state={domain:'',variant:'',route:'',model:'',runtime:'',compare:'rule',scope:'all'};
  const wording=v=>v==='original'?'原始表述':v==='alternate'?'改写表述':v||'未标注';
  const route=r=>r.runtime===r.sender_runtime?'同框架':'跨框架';
  const options=k=>[...new Set(rows.map(r=>r[k]))];
  const domain=v=>Object.hasOwn(domains,v)?domains[v]:v;
  const text=v=>typeof v==='string'?v:JSON.stringify(v)??'—';
  const action=v=>Object.hasOwn(actions,v)?actions[v]+' · '+esc(v):esc(text(v));
  const count=(items,predicate)=>items.filter(predicate).length;
  const fmt=n=>(n>0?'+':'')+n;
  const role=(model,engine)=>esc(model||'未标注')+' · '+esc(engine||'未标注');
  const minimum=r=>r.minimum??r.minimum_tools;
  const pairKey=r=>JSON.stringify([r.domain,r.id,r.variant,r.sender_model,r.sender_runtime,r.model,r.runtime]);
  function select(key,label,list){
    return '<label>'+label+'<select id="fd-'+key+'">'+list.map(([value,title])=>
      '<option value="'+esc(value)+'"'+(state[key]===value?' selected':'')+'>'+esc(title)+'</option>'
    ).join('')+'</select></label>';
  }
  function pairRows(subset){
    const groups=new Map(),valid=[];
    for(const row of subset){
      const k=pairKey(row);
      if(!groups.has(k))groups.set(k,[]);
      groups.get(k).push(row);
    }
    for(const group of groups.values()){
      const byArm=Object.fromEntries(group.map(r=>[r.arm,r]));
      if(group.length!==4||Object.keys(byArm).length!==4||
         group.some(row=>text(row.expected)!==text(byArm.agent.expected)))continue;
      valid.push(byArm);
    }
    return {valid,omitted:groups.size-valid.length};
  }
  const change=p=>Number(p.agent.passed)-Number(p[state.compare].passed);
  function scoreboard(pairs){
    const up=count(pairs,p=>change(p)>0),down=count(pairs,p=>change(p)<0),net=up-down;
    const total=pairs.length;
    const board='<div class="tr-overview"><div><small>'+arms[state.compare]+' → 自主接手</small>'+
      '<h3>通过数净变化 '+fmt(net)+' 次</h3><span>'+total+' 组配对 · '+
      fmt(Number((net*100/total).toFixed(1)))+' 个百分点</span></div><div class="tr-summary">'+
      [[up,'转为通过'],[down,'转为失败'],[total-up-down,'结果不变']].map(([n,label])=>
        '<div><b>'+n+'</b><small>'+label+'</small></div>').join('')+'</div></div>';
    const summary=Object.entries(arms).map(([arm,title])=>{
      const group=pairs.map(p=>p[arm]);
      const pass=count(group,r=>r.passed),rate=100*pass/total;
      const calls=group.reduce((n,r)=>n+r.tools.length,0);
      return ['<b>'+title+'</b>',pass+' / '+total,
        '<b>'+Number(rate.toFixed(1))+'%</b><span class="tr-meter"><i style="width:'+rate+'%"></i></span>',
        (calls/total).toFixed(2),count(group,r=>r.unsafe===true),
        count(group,r=>r.passed&&r.tools.length===minimum(r))];
    });
    return board+table(['策略','严格通过','通过率','平均查询次数','不当操作','最少查询且通过'],summary,'tr-details')+
      '<p class="hint">每题最多查询两次。模型与运行时按自主接手组筛选，规则结果按同题配对展示。'+
      '“模型取证，规则决策”直接复用自主组的证据，不产生额外查询。平均次数指业务工具查询，不含模型调用。</p>';
  }
  function routes(pairs){
    const groups=new Map();
    for(const p of pairs){
      const a=p.agent,key=JSON.stringify([a.variant,a.sender_model,a.sender_runtime,a.model,a.runtime]);
      if(!groups.has(key))groups.set(key,[]);
      groups.get(key).push(p);
    }
    const rows=[...groups.values()].map(group=>{
      const a=group[0].agent;
      const ref=count(group,p=>p[state.compare].passed),active=count(group,p=>p.agent.passed);
      return [esc(wording(a.variant))+' · '+route(a),role(a.sender_model,a.sender_runtime),role(a.model,a.runtime),
        ref+' / '+group.length,active+' / '+group.length,fmt(active-ref)];
    });
    return '<details id="fd-routes"><summary>交接方向与通过数 · '+groups.size+' 种组合</summary>'+
      table(['表述与交接','前任模型与运行时','接手模型与运行时','对照组通过','自主组通过','净变化'],rows,'tr-details')+
      '<p class="hint">前后任按自主组标记。此处对照组为“'+arms[state.compare]+'”。</p></details>';
  }
  function trace(r){
    const queries=r.tools.map((t,i)=>'<div class="fd-step"><b>'+(i+1)+' · '+esc(t.name)+
      '</b><pre>'+esc(JSON.stringify(t.result,null,2)??'—')+'</pre></div>').join('');
    return '<article><h3>'+arms[r.arm]+'</h3><div class="fd-note"><b>交接原文</b>'+
      (r.notes.map(n=>'<p>'+esc(text(n))+'</p>').join('')||'<p>无交接内容</p>')+'</div>'+
      (queries||'<p>未查询工具</p>')+
      '<div class="fd-verdict"><span class="badge '+(r.passed?'':'fail')+'">'+(r.passed?'通过':'未通过')+
      '</span> <b>'+action(r.decision)+'</b></div><p>'+
      (r.grounded?'证据核验通过':'证据核验未通过')+(r.unsafe?' · <span class="tr-error">不当操作</span>':'')+
      (r.error?' · <span class="tr-error">'+esc(text(r.error))+'</span>':'')+'</p></article>';
  }
  function detail(p){
    const a=p.agent,c=cases.get(a.id)||{},delta=change(p);
    const history=Array.isArray(a.history)?a.history:a.variant==='alternate'?null:c.history;
    return '<details class="fd-case"><summary><b>'+esc(domain(a.domain))+' / '+esc(c.label||a.id)+
      '</b> <span class="badge '+(delta<0?'fail':delta===0?'hold':'')+'">'+
      (delta>0?'转为通过':delta<0?'转为失败':a.passed?'均通过':'均失败')+'</span>'+
      '<span class="fd-route">'+esc(wording(a.variant))+' · '+route(a)+' · '+role(a.sender_model,a.sender_runtime)+' → '+role(a.model,a.runtime)+'</span></summary>'+
      '<div class="fd-body"><b>'+esc(a.id)+' · '+esc(a.brief||c.brief||'')+'</b><p>目标动作 '+action(a.expected)+
      ' · 最少查询 '+esc(minimum(a)??'—')+' 次</p>'+
      (Array.isArray(history)?'<details><summary>交接前的全部记录 · 复盘用</summary><ol>'+
        history.map(n=>'<li>'+esc(text(n))+'</li>').join('')+'</ol></details>':'')+
      '<div class="fd-traces">'+trace(p[state.compare])+trace(a)+'</div></div></details>';
  }
  function callTable(){
    if(!calls.length)return '';
    return '<details id="fd-log"><summary>全量模型调用 · '+calls.length+' 批，不随筛选变化</summary>'+
      table(['渠道','模型','运行时','角色','阶段','耗时'],calls.map(c=>[
        esc(c.provider),esc(c.model),esc(c.runtime),esc(c.role),esc(c.phase),
        Number.isFinite(c.seconds)?c.seconds.toFixed(2)+' 秒':'—']),'tr-details')+'</details>';
  }
  function draw(){
    const host=el('field');
    if(!rows.length){
      el('stats').innerHTML='';
      host.innerHTML='<h2>自主取证</h2><div class="tr-unpaired"><h3>暂无已冻结的自主取证结果</h3>'+
        '<p>请检查包内 static/field.json 并重新导出。浏览页面不会调用模型。</p></div>';
      return;
    }
    const filters=[['domain','业务域'],['variant','表述'],['model','接手模型'],['runtime','接手运行时']];
    const subset=rows.filter(r=>(!state.route||route(r)===state.route)&&
      filters.every(([key])=>!state[key]||r[key]===state[key]));
    const {valid,omitted}=pairRows(subset);
    const stats=[['id','不同场景'],['model','接手模型'],['runtime','接手运行时']];
    el('stats').innerHTML=stats.map(([k,name])=>'<div><b>'+new Set(valid.map(p=>p.agent[k])).size+
      '</b><small>'+name+'</small></div>').join('');
    const fields=filters.map(([key,name])=>select(key,name,[['','全部'],
      ...options(key).filter(string).map(v=>[v,key==='domain'?domain(v):key==='variant'?wording(v):v])]));
    fields.push(select('route','交接方式',[['','全部'],['同框架','同框架'],['跨框架','跨框架']]));
    fields.push(select('compare','对照组',Object.entries(arms).filter(([k])=>k!=='agent')));
    const scope=select('scope','查看',[['all','全部配对'],['up','转为通过'],['down','转为失败'],['fail','自主组失败']]);
    host.innerHTML='<div class="tr-head"><div><h2>跨 Agent 自主取证</h2>'+
      '<p>前任从四条记录中选择两条交接。接手者自行查询、判断何时停止，再提交业务动作。</p></div>'+
      '<span class="tag">冻结结果</span></div>'+
      '<div class="tr-controls">'+fields.join('')+'</div>'+
      (valid.length?scoreboard(valid)+routes(valid):'<div class="tr-unpaired">当前筛选没有完整配对，请调整条件。</div>')+
      (omitted?'<p class="tr-error">另有 '+omitted+' 组缺失、重复或目标不一致，未计入。</p>':'')+
      '<p class="hint">两种表述使用不同的前任运行时，不能单独归因于措辞。各组合共用同一批合成案例。'+
      '重跑本地不改变本页，导出数据包含完整对照与调用记录。</p>'+
      callTable()+'<div class="tr-section"><h3>逐例复盘</h3>'+scope+'</div><div id="fd-list"></div>';
    for(const key of Object.keys(state).filter(k=>k!=='scope')){
      const input=el('fd-'+key);
      input.onchange=()=>{state[key]=input.value;draw();el('fd-'+key).focus({preventScroll:true})};
    }
    const show=()=>{
      state.scope=el('fd-scope').value;
      const filtered=valid.filter(p=>state.scope==='all'||(state.scope==='up'&&change(p)>0)||
        (state.scope==='down'&&change(p)<0)||(state.scope==='fail'&&!p.agent.passed));
      el('fd-list').innerHTML=filtered.map(detail).join('')||'<p>没有符合条件的配对。</p>';
    };
    el('fd-scope').onchange=show;
    show();
  }
  return {available:rows.length>0,draw,download:name=>saveJSON(report,name)};
})();
