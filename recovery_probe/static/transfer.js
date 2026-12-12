// Frozen validation is independent of the local benchmark and its replay endpoint.
const transferView=(()=>{
  const report=JSON.parse(document.getElementById('transfer-data').textContent);
  const prose=JSON.parse(document.getElementById('prose-data').textContent);
  const arms={baseline:'基础输入',structured:'结构化输入',evidence:'补充证据',rule:'本地规则'};
  const runtimesMap=new Map([['langgraph','LangGraph'],['pydanticai','PydanticAI']]);
  const runtimeName=r=>runtimesMap.get(String(r).toLowerCase())||r;
  const names=new Map([['delivery','快递改约'],['course','课程报名'],['warehouse','采购补货'],['conference','会议排程']]);
  const domainName=r=>names.get(r)||r;
  const reasons=new Map([['invalid_action','动作无效'],['invalid_plan','计划无效'],['duplicate','重复写入'],
    ['revoked_write','撤回后写入'],['review_required','未按要求转交人工'],['false_reuse','误用其他申请的记录'],
    ['unnecessary_review','事后核验可自动处理，当时因证据不足转交人工'],['wrong_action','动作不符'],['incorrect_effect','业务结果不符'],
    ['revived','撤销事项被重启'],['blocked_errors','阻塞状态错误'],['missed','漏办'],['stale','交付已过期'],['redone','重复执行']]);
  const rows=(report?.results||[]).filter(r=>r&&Object.hasOwn(arms,r.arm)
    &&typeof r.domain==='string'&&r.domain&&typeof r.runtime==='string'&&r.runtime
    &&typeof r.id==='string'&&r.id&&typeof r.passed==='boolean'&&Number.isInteger(r.repeat));
  const calls=(report?.calls||[]).filter(r=>r&&typeof r.runtime==='string'&&typeof r.domain==='string');
  const models=rows.filter(r=>r.arm!=='rule');
  const domains=[...new Set(rows.map(r=>r.domain))];
  const runtimes=[...new Set(models.map(r=>r.runtime))];
  const options=[['baseline','evidence'],['structured','evidence'],['baseline','structured']]
    .filter(pair=>pair.every(arm=>models.some(r=>r.arm===arm)));
  const state={domain:'',runtime:'',compare:0,scope:'fail'};
  const count=(xs,f)=>xs.filter(f).length;
  const success=r=>r.passed;
  const signed=n=>n>0?'+'+n:String(n);
  const channel=r=>r.arm==='rule'?'本地规则':runtimeName(r.runtime);
  const text=x=>typeof x==='object'&&x!==null?JSON.stringify(x):String(x??'—');
  const action=x=>{
    const sequence=text(x).split(',').map(s=>s.trim());
    if(sequence.length===4&&sequence.every(s=>Object.hasOwn(labels,s)))
      return sequence.map((s,i)=>'ABCD'[i]+' '+esc(labels[s])).join(' · ');
    return esc(Object.hasOwn(labels,x)?labels[x]+' · '+x:text(x));
  };
  const matchesDomain=r=>!state.domain||r.domain===state.domain;
  const inFilter=r=>matchesDomain(r)&&(!state.runtime||r.runtime===state.runtime);
  const key=parts=>JSON.stringify(parts);

  function group(items,fields){
    const sets=new Map();
    for(const item of items){
      const id=key(fields.map(k=>item[k]));
      if(!sets.has(id))sets.set(id,[]);
      sets.get(id).push(item);
    }
    return [...sets.values()];
  }
  function paired(items,left,right){
    const valid=[];
    let omitted=0;
    for(const subset of group(items.filter(r=>r.arm===left||r.arm===right),['runtime','domain','id','repeat'])){
      const a=subset.find(r=>r.arm===left),b=subset.find(r=>r.arm===right);
      if(!a||!b||subset.length!==2||text(a.expected)!==text(b.expected)){omitted++;continue}
      valid.push({a,b,change:Number(b.passed)-Number(a.passed)});
    }
    const up=count(valid,p=>p.change>0),down=count(valid,p=>p.change<0);
    return {valid,omitted,up,down,net:up-down};
  }
  function percent(items){
    if(!items.length)return '—';
    const good=count(items,success),pct=100*good/items.length;
    return '<span class="tr-rate"><b>'+good+' / '+items.length+'</b> '+Number(pct.toFixed(1))+'%</span>'+
      '<span class="tr-meter"><i style="width:'+pct+'%"></i></span>';
  }
  function select(id,label,items,current){
    return '<label>'+esc(label)+'<select id="tr-'+id+'">'+items.map(([value,name])=>
      '<option value="'+esc(value)+'"'+(String(current)===String(value)?' selected':'')+'>'+esc(name)+'</option>'
    ).join('')+'</select></label>';
  }
  function detailList(items,pairs,scope){
    if(scope==='up'||scope==='down'){
      const moved=pairs.filter(p=>scope==='up'?p.change>0:p.change<0);
      if(!moved.length)return '<p>当前范围内没有这一类配对变化。</p>';
      return table(['业务域 · 运行时','场景 · 轮次','对照决策','比较决策','预期'],moved.map(({a,b})=>[
        esc(domainName(a.domain))+' · '+esc(channel(a)),caseName(a),decision(a),decision(b),action(a.expected)
      ]),'tr-details');
    }
    const selected=scope==='fail'?items.filter(r=>!r.passed||r.error):items;
    if(!selected.length)return '<p>当前筛选范围内没有'+(scope==='fail'?'失败或报错记录。':'记录。')+'</p>';
    return table(['业务域 · 运行时','场景 · 轮次','输入','实际决策','预期'],selected.map(r=>[
      esc(domainName(r.domain))+' · '+esc(channel(r)),caseName(r),esc(arms[r.arm]),decision(r),action(r.expected)
    ]),'tr-details');
  }
  function caseName(r){
    return '<b>'+esc(r.label||r.id)+'</b><br><span class="mono">'+esc(r.id)+' · #'+r.repeat+'</span>';
  }
  function decision(r){
    if(r.error==='unnecessary_review'&&!r.passed&&r.decision==='review')
      return '<span class="badge hold">未自动完成</span> '+action(r.decision)+
        '<div class="muted">'+reasons.get(r.error)+'</div><span class="mono">unnecessary_review</span>';
    const reason=reasons.get(text(r.error).split('.').pop());
    return '<span class="badge '+(r.passed?'':'fail')+'">'+(r.passed?'通过':'失败')+'</span> '+action(r.decision)+
      (r.error?'<div class="tr-error">'+(reason?reason+' · ':'')+esc(text(r.error))+'</div>':'')+
      (r.lucky===true?'<div class="tr-error">命中目标，依据不足</div>':'');
  }
  function pairedTable(items,left,right){
    const pairs=paired(items,left,right),n=pairs.valid.length;
    if(!left||!right||!n){
      return '<div class="tr-unpaired">当前范围没有能一一配对的两组结果。下方保留各组独立通过数。</div>';
    }
    const heading=esc(arms[left])+' → '+esc(arms[right]);
    const body=group(items,['domain','runtime']).map(groupRows=>{
      const p=paired(groupRows,left,right),first=groupRows[0],size=p.valid.length;
      const value=size?signed(p.net):'—';
      return [esc(domainName(first.domain)),esc(channel(first)),size,
        size?percent(p.valid.map(x=>x.a)):'—',size?percent(p.valid.map(x=>x.b)):'—',
        size?p.up:'—',size?p.down:'—','<b class="'+(p.net<0?'tr-error':'')+'">'+value+'</b>'];
    });
    const unchanged=n-pairs.up-pairs.down,old=count(pairs.valid,p=>p.a.passed),now=old+pairs.net;
    return '<div class="tr-overview"><div><small>同一模型 · '+heading+'</small><h3>净变化 '+signed(pairs.net)+' 例</h3>'+
      '<span>已配对 '+n+' 组 · 通过 '+old+' → '+now+'</span></div><div class="tr-summary">'+
      [[pairs.up,'转为通过'],[pairs.down,'转为失败'],[unchanged,'结果不变']].map(([num,label])=>
        '<div><b>'+num+'</b><small>'+label+'</small></div>').join('')+'</div></div>'+
      table(['业务域','运行时','配对数',arms[left]+'通过',arms[right]+'通过','进步','退步','净变化'],body,'tr-pairs')+
      '<p class="hint">仅对同一业务域、运行时、场景 ID 和轮次且预期一致的两条结果配对。净变化为进步数减退步数。'+
      (pairs.omitted?'另有 '+pairs.omitted+' 组缺失、重复或预期不同，已排除。':'')+'</p>';
  }
  function draw(){
    const host=el('transfer');
    if(!rows.length){
      el('stats').innerHTML='';
      host.innerHTML='<h2>跨域验证</h2><div class="tr-unpaired"><h3>暂无可展示的冻结结果</h3>'+
        '<p>将有效的验证结果放入包内 <code>static/transfer.json</code>，再刷新本地页面或重新导出报告。重跑本地只执行无模型实验。</p></div>';
      return;
    }
    const selected=models.filter(inFilter);
    const control=prose?.protocol==='evidence-prose-v1'&&prose?.model===report.model&&
      prose?.fixture_sha256===report.fixture_sha256&&report.protocol==='paired-transfer-v1'
      ?prose.results.filter(inFilter).map(r=>({...r,arm:'prose'})):[];
    const formatPairs=paired([...selected.filter(r=>r.repeat===1),...control],'evidence','prose').valid;
    const ncases=new Set(selected.map(r=>r.id)).size;
    const rules=rows.filter(r=>r.arm==='rule'&&matchesDomain(r));
    const logs=calls.filter(r=>r.arm!=='rule'&&inFilter(r));
    const [left,right]=options[state.compare]||[];
    const pairs=paired(selected,left,right).valid;
    const subset=[...selected,...rules];
    const stats=[[new Set(subset.map(r=>r.domain)).size,'业务域'],
      [new Set(selected.map(r=>r.runtime)).size,'模型运行时'],[selected.length,'模型判定记录']];
    el('stats').innerHTML=stats.map(([n,label])=>'<div><b>'+n+'</b><small>'+label+'</small></div>').join('');
    const controls=[
      select('domain','业务域',[['','全部业务域'],...domains.map(x=>[x,domainName(x)])],state.domain),
      runtimes.length>1?select('runtime','运行时',[['','全部运行时'],...runtimes.map(x=>[x,runtimeName(x)])],state.runtime):'',
      options.length>1?select('compare','配对比较',options.map(([a,b],i)=>[i,arms[a]+' → '+arms[b]]),state.compare):''
    ];
    const grounded=selected.length>0&&selected.every(r=>typeof r.grounded==='boolean');
    const raw=group(selected,['domain','runtime','arm']).map(g=>[
      esc(domainName(g[0].domain)),esc(channel(g[0])),arms[g[0].arm],percent(g),
      ...(grounded?[count(g,r=>r.grounded)]:[]),count(g,r=>!r.passed)
    ]);
    const callDetail=logs.length?'<details><summary>模型调用记录 · '+logs.length+' 条</summary>'+
      table(['业务域','运行时','输入','轮次','模型','耗时','状态'],logs.map(r=>[
        esc(domainName(r.domain)),esc(channel(r)),esc(arms[r.arm]||r.arm),esc(r.repeat),esc(r.model),
        Number.isFinite(r.seconds)?r.seconds.toFixed(2)+' 秒':'—',esc(r.status)
      ]),'tr-calls')+'</details>':'';
    const details=[['fail','失败与报错'],...(pairs.length?[['up','进步配对'],['down','退步配对']]:[]),['all','全部决策']];
    if(!details.some(([value])=>state.scope===value))state.scope='fail';
    const invalid=report.results.length-rows.length;
    const note=live?'“重跑本地”只更新其他页签的无模型实验，本页保持冻结。':'此页读取已保存的结果，浏览时不会调用模型。';
    host.innerHTML='<div class="tr-head"><div><h2>跨域验证</h2><p>固定合成场景。'+note+'</p></div>'+
      '<span class="tag">冻结结果</span></div>'+
      '<p class="tr-meta">'+esc(report.model||'模型未记录')+' · '+esc(report.generated||'日期未记录')+' · '+esc(text(report.protocol))+'</p>'+
      '<p class="hint">基础输入展示匹配数量，结构化输入增加申请编号，补充证据再加入投递状态。</p>'+
      (invalid?'<p class="tr-error">有 '+invalid+' 条记录缺失必要字段，未纳入统计。</p>':'')+
      '<div class="tr-controls">'+controls.join('')+'</div>'+
      (selected.length?pairedTable(selected,left,right):'<p>当前业务域没有模型结果。</p>')+
      (selected.some(r=>r.error==='unnecessary_review')?
        '<p class="hint">汇总所有输入组的 '+selected.length+' 条模型判定，其中 '+count(selected,r=>r.error==='unnecessary_review')+' 条因证据不足转交人工。事后核验可自动处理，按本次标准计为未通过，未发生错误写入。</p>':'')+
      (raw.length?'<details '+(!pairs.length?'open':'')+'><summary>各组原始通过数 · 含未配对记录</summary>'+
        table(['业务域','运行时','输入','通过 / 总数',...(grounded?['有依据通过']:[]),'失败'],raw,'tr-raw')+
        '<p class="hint">沿用冻结结果的通过标记。每条记录代表一次场景判定，一次模型请求可包含多个场景。</p></details>':'')+
      callDetail+
      '<p class="hint">筛选后包含 '+ncases+' 个不同场景。重复轮次和不同运行时共享同一批案例。</p>'+
      (formatPairs.length?'<div class="tr-rule"><h3>补充对照 · 相同事实，换种写法</h3>'+
        '<p>主实验结束后，将完整证据逐项转写为英文短句，与第一轮同题配对。只比较呈现形式，另计调用。</p><div>'+
        '<span>结构化证据 '+percent(formatPairs.map(p=>p.a))+'</span>'+
        '<span>完整文字 '+percent(formatPairs.map(p=>p.b))+'</span></div>'+
        '<p>决策相同 '+count(formatPairs,p=>p.a.decision===p.b.decision)+' / '+formatPairs.length+' 组。'+
        '该组文字由模板生成，未测试自动摘要的保真度。</p><button id="tr-prose">下载补充对照 JSON</button></div>':'')+
      (rules.length?'<div class="tr-rule"><h3>独立规则基线</h3><p>仅按业务域筛选，无模型调用，不计入上方配对。</p>'+
        '<div>'+group(rules,['domain']).map(g=>'<span>'+esc(domainName(g[0].domain))+' '+percent(g)+'</span>').join('')+'</div></div>':'')+
      '<div class="tr-section"><h3>决策明细</h3>'+select('scope','查看',details,state.scope)+'</div>'+
      '<div id="tr-list" aria-live="polite"></div>';
    if(el('tr-prose'))el('tr-prose').onclick=()=>saveJSON(prose,'prose-control');
    for(const name of ['domain','runtime','compare']){
      const input=el('tr-'+name);
      if(input)input.onchange=()=>{
        state[name]=name==='compare'?Number(input.value):input.value;
        draw();
        el('tr-'+name)?.focus({preventScroll:true});
      };
    }
    const show=()=>{state.scope=el('tr-scope').value;el('tr-list').innerHTML=detailList(subset,pairs,state.scope)};
    el('tr-scope').onchange=show;
    show();
  }
  return {draw,available:rows.length>0,download:name=>saveJSON(report,name)};
})();
