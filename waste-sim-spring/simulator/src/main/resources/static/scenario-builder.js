'use strict';
const $ = id => document.getElementById(id);
const names = {LARGE_5TON:'대형 · 5톤',MEDIUM_2P5T:'중형 · 2.5톤',SMALL_1TON:'소형 · 1톤',APPLY:'교통량 반영',IGNORE:'교통량 반영 안 함',LEGACY_CONSTANT:'구간별 고정 이동시간',ZONE_PROXY_HYBRID:'교통 구역을 이용한 근사',CONTIGUOUS:'연속된 건물을 같은 구역에 배정',ROUND_ROBIN:'구역에 번갈아 배정',PAPER_BASELINE:'직업별 배출 시각 · 논문 기준선',POHANG_ACTUAL:'20:00~06:00 안에서 배출',BlueCollar:'생산직',Student:'학생',Housewife:'전업주부',NightShift:'야간 교대',OfficeWorker:'직장인','jangryang-weekday':'평일 실측 교통','jangryang-volume-weekday':'평일 통행량 기반 교통'};
const metricNames = {meanComplaints:'평균 민원 수',stdComplaints:'민원 수 변동',complaintsByOccupation:'직업별 민원',truckUtilizationPercent:'차량 가동률',uncollectedDemandKg:'미수거량',peakFillKg:'최대 적재량',peakFillRatio:'최대 적재율',siteCapacityKg:'수거장 용량',complaintThresholdRatio:'민원 기준',residualWasteKg:'잔여 폐기물',avgRouteDurationMinutes:'평균 운행 시간'};
let templates=[], regions=[], values={}, origins={}, plan=null, planId, requestId, busy=false;
const element = (tag,text,cls) => {const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;};
const label = t => t.answerKey==='collectionTimeMinutes'?'수거 시각':t.label||t.answerKey;
const time = n => `${String(Math.floor(n/60)).padStart(2,'0')}:${String(n%60).padStart(2,'0')}`;
const display = (t,v) => t.answerKey==='collectionTimeMinutes'?time(v):Array.isArray(v)?v.map(x=>names[x]||x).join(', '):names[v]||String(v);
async function call(name,args){
  const response=await fetch('/mcp',{method:'POST',signal:AbortSignal.timeout(30000),headers:{'Content-Type':'application/json'},body:JSON.stringify({jsonrpc:'2.0',id:Date.now(),method:'tools/call',params:{name,arguments:args}})});
  if(!response.ok)throw Error(`서버 응답 오류 (${response.status})`);
  const rpc=await response.json();if(rpc.error)throw Error(rpc.error.message);
  const text=rpc.result?.content?.filter(x=>x.type==='text').map(x=>x.text).join('\n');
  if(rpc.result?.isError)throw Error(text||'요청 처리 실패');
  let data=text;for(let i=0;i<2&&typeof data==='string';i++){try{data=JSON.parse(data);}catch{break;}}return data;
}
function changed(){ $('result').replaceChildren();$('status').textContent='조건이 변경되었습니다. 필요한 항목을 다시 확인해주세요.'; }
function comparison(){
  if($('mode').value!=='COMPARE')return {variableAnswerKey:'',variableValues:[]};
  const t=templates.find(x=>x.answerKey===$('variable').value);
  const raw=$('variants').value.trim();if(!raw)throw Error('비교할 값을 두 개 이상 입력해주세요.');
  const parts=raw.split(',').map(x=>x.trim());
  const parsed=parts.map(x=>{
    if(t.answerKey==='collectionTimeMinutes'){if(!/^([01]\d|2[0-3]):[0-5]\d$/.test(x))throw Error('수거 시각은 06:00, 12:00처럼 입력해주세요.');const [h,m]=x.split(':').map(Number);return h*60+m;}
    if(t.valueType==='ENUM'){if(!t.allowed.includes(x))throw Error('안내된 비교 값 코드 중에서 선택해주세요.');return x;}
    const n=Number(x);if(!x||!Number.isFinite(n))throw Error('비교 값은 숫자로 입력해주세요.');return n;
  });
  if(new Set(parsed).size<2)throw Error('서로 다른 비교 값을 두 개 이상 입력해주세요.');
  return {variableAnswerKey:t.answerKey,variableValues:parsed};
}
function payload(){const c=comparison();const answers={...values},o={...origins};if(c.variableAnswerKey){delete answers[c.variableAnswerKey];o[c.variableAnswerKey]='USER';}return {answers,origins:o,...c,...(planId?{planId}:{}),...(requestId?{requestId}:{})};}
function render(){
  $('fields').replaceChildren();
  const instances=new Map((plan?.instances||[]).map(x=>[x.answerKey,x]));
  for(const t of templates){
    const k=t.answerKey,inst=instances.get(k);
    if(inst?.status==='NOT_GENERATED'||inst?.status==='DEFERRED'||($('mode').value==='COMPARE'&&k===$('variable').value))continue;
    const box=element('div',undefined,'field'),lab=element('label',label(t));lab.htmlFor='f-'+k;
    lab.append(element('span',{INTENT:'운영·실험 선택',DATA:'대상 자료',ASSUMPTION:'모델 가정'}[t.decisionRole]||'', 'badge'));box.append(lab);
    let input;
    if(t.allowed?.length){input=element('select');if(t.valueType==='ENUM_LIST')input.multiple=true;else {const blank=element('option','선택해주세요');blank.value='';input.append(blank);}for(const v of t.allowed){const op=element('option',names[v]||v);op.value=v;op.selected=Array.isArray(values[k])?values[k].includes(v):values[k]===v;input.append(op);}}
    else{input=element('input');input.type=k==='collectionTimeMinutes'?'time':['INTEGER','NUMBER'].includes(t.valueType)?'number':'text';if(input.type==='number'){input.step=t.valueType==='INTEGER'?'1':'any';if(t.min!=null)input.min=t.min;if(t.max!=null)input.max=t.max;}input.value=values[k]==null?'':k==='collectionTimeMinutes'?time(values[k]):Array.isArray(values[k])?values[k].join(', '):values[k];}
    input.id='f-'+k;
    input.addEventListener(input.tagName==='SELECT'?'change':'input',()=>{let v;if(input.multiple)v=Array.from(input.selectedOptions,x=>x.value);else if(input.value==='')v=undefined;else if(input.type==='time'){const [h,m]=input.value.split(':').map(Number);v=h*60+m;}else if(input.type==='number')v=Number(input.value);else if(t.valueType==='INTEGER_LIST')v=input.value.split(',').map(Number);else v=input.value;if(v===undefined||Array.isArray(v)&&!v.length){delete values[k];delete origins[k];}else{values[k]=v;origins[k]='USER';}box.querySelector('.source').textContent='직접 입력';changed();});
    box.append(input,element('p',t.question,'hint'));
    if(inst?.reason)box.append(element('p',inst.reason.message,'error'));
    if(plan?.onlyFor?.[k])box.append(element('p','일부 비교 조건에서만 필요: '+JSON.stringify(plan.onlyFor[k]),'hint'));
    const def=plan?.derivedDefaults?.[k]??t.defaultValue;
    if(def!=null){const b=element('button','기본값 사용 · '+display(t,def),'default');b.type='button';b.onclick=()=>{values[k]=structuredClone(def);origins[k]='MODEL_DEFAULT';changed();render();};const details=element('details');details.append(element('summary','기본값 근거'),element('p',t.defaultBasis||'서버가 제안한 기본값','hint'));box.append(b,details);}
    box.append(element('p',values[k]===undefined?'아직 선택하지 않음':origins[k]==='MODEL_DEFAULT'?'기본값 사용을 선택함':'직접 입력', 'source'));
    $('fields').append(box);
  }
}
async function refresh(){
  plan=await call('plan_subtasks',payload());planId=plan.planId;
  // Discard answers whose conditions are no longer applicable.
  for(const i of plan.instances||[])if(i.status==='NOT_GENERATED'){delete values[i.answerKey];delete origins[i.answerKey];}
  render();const pending=(plan.instances||[]).filter(x=>!['FILLED','NOT_GENERATED'].includes(x.status));
  $('status').textContent=plan.complete?'필요한 항목이 채워졌습니다. 시나리오를 생성하여 전체 구성을 검증하세요.':`추가 확인이 필요한 항목 ${pending.length}개가 있습니다. 위 질문에 답한 뒤 다시 확인해주세요.`;
  return plan;
}
async function run(action){if(busy)return;busy=true;$('controls').disabled=true;try{await action();}catch(e){$('status').textContent=e.message;}finally{busy=false;$('controls').disabled=false;}}
function updateComparison(){const on=$('mode').value==='COMPARE';$('comparison').hidden=!on;const t=templates.find(x=>x.answerKey===$('variable').value);$('variant-help').textContent=t?.answerKey==='collectionTimeMinutes'?'쉼표로 구분한 시각을 입력하세요. 예: 06:00, 12:00, 18:00':t?.allowed?.length?t.allowed.map(v=>`${names[v]||v}: ${v}`).join(' / '):'쉼표로 구분한 숫자를 입력하세요. 각 값은 별도 조건으로 실행됩니다.';changed();render();}
$('mode').onchange=updateComparison;$('variable').onchange=()=>{$('variants').value='';updateComparison();};$('variants').oninput=changed;$('request').oninput=changed;
$('region').onchange=()=>{$('region-note').textContent=regions.find(r=>r.id===$('region').value)?.source||'';changed();};
$('check').onclick=()=>run(refresh);
$('builder').onsubmit=e=>{e.preventDefault();run(async()=>{
  const observations=Array.from(document.querySelectorAll('#metrics input:checked'),x=>x.value);if(!observations.length)throw Error('확인할 결과를 하나 이상 선택해주세요.');
  const p=await refresh();if(!p.complete)return;
  const a=payload(),purpose={mode:$('mode').value,observations};
  if(purpose.mode==='COMPARE'){purpose.comparisonKey=a.variableAnswerKey;purpose.comparisonValues=a.variableValues;}
  else {
    // The existing server requires a nonempty experiment frame even for one run.
    a.variableAnswerKey='days';a.variableValues=[a.answers.days];delete a.answers.days;
  }
  const result=await call('build_scenario',{...a,values:a.answers,regionId:$('region').value,request:$('request').value,observations,purpose});
  requestId=result.requestId||requestId;
  $('result').replaceChildren();
  if(!result.valid||!result.scenarioId){
    $('status').textContent='서버 검증에서 보완할 조건을 발견했습니다.';
    const errors=[...(result.blocks||[]),...(result.branchBlocks||[]),...(result.backVerificationBlocks||[]),...(result.requirementErrors||[]),...(result.purposeCheck?.reasons||[])];
    const list=element('ul');for(const error of [...new Set(errors.map(x=>typeof x==='string'?x:x.message||JSON.stringify(x)))])list.append(element('li',error));
    $('result').append(element('h2','조건을 수정해주세요'),list);
    const details=element('details');details.append(element('summary','서버 검증 상세 보기'),element('pre',JSON.stringify(result,null,2)));$('result').append(details);return;
  }
  $('status').textContent='시나리오가 생성되었습니다. 실행 전 확인 화면에서 설정과 가정을 검토해주세요.';
  $('result').append(element('h2','시나리오 준비 완료'),element('p','입력한 목적과 조건을 기존 서버에서 검증했습니다. 아직 실행하지 않았습니다.'));
  const link=element('a','생성한 시나리오 확인하기 →');link.href='/?id='+encodeURIComponent(result.scenarioId);$('result').append(link);$('result').scrollIntoView({behavior:'smooth',block:'center'});
});};
run(async()=>{const data=await call('get_templates',{});templates=data.templates;regions=data.regions;
  for(const r of regions){const op=element('option',r.label);op.value=r.id;$('region').append(op);}$('region').onchange();
  for(const k of data.taskManifest?.observations||Object.keys(metricNames)){const key=typeof k==='string'?k:k.key;if(!key)continue;const lab=element('label');const check=element('input');check.type='checkbox';check.value=key;check.onchange=changed;lab.append(check,document.createTextNode(metricNames[key]||key));$('metrics').append(lab);}
  for(const t of templates.filter(t=>['INTEGER','NUMBER','ENUM'].includes(t.valueType)&&t.generateWhen==='ALWAYS'||t.answerKey==='collectionTimeMinutes')){const op=element('option',label(t));op.value=t.answerKey;$('variable').append(op);}$('variable').value='collectionTimeMinutes';
  await refresh();updateComparison();$('status').textContent='목적과 결과를 선택하고, 아래 조건을 채워주세요.';
});

