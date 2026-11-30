// DOM/canvas logic checks; these do not claim browser or visual acceptance.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import {performance} from 'node:perf_hooks';

const snapshot=JSON.parse(fs.readFileSync(new URL('./fixtures/scatter.json',import.meta.url),'utf8'));
const realEmbedded=JSON.stringify(snapshot);
const fixture=JSON.parse(realEmbedded);
for(const persona of fixture.snapshot.turn_lengths.personas) {
  if(persona.id!=='system')Object.assign(persona,{connected:false,points:[],reason:'test fixture: not exported'});
}
const expectedTotal=fixture.snapshot.turn_lengths.personas[0].points.length;
const embedded=JSON.stringify(fixture);
const script=fs.readFileSync(new URL('../web/app.js',import.meta.url),'utf8');
const elements=new Map();
const labels=[];
const pointStyles=[];
let lastRadius;
const ctx=new Proxy({fillText(text){labels.push(text);},arc(x,y,radius){lastRadius=radius;},fill(){pointStyles.push({radius:lastRadius,opacity:this.globalAlpha});}}, {get(target,key){return target[key] ?? (()=>{});},set(target,key,value){target[key]=value;return true;}});
class Element {
  constructor(){Object.assign(this,{innerHTML:'',textContent:'',hidden:false,checked:false,clientWidth:1000,offsetWidth:250,style:{},dataset:{},attrs:{},handlers:{},classList:{toggle(){}}});}
  addEventListener(key,callback){(this.handlers[key]??=[]).push(callback);}
  emit(key,event={}){for(const callback of this.handlers[key]??[])callback(event);}
  setAttribute(key,value){this.attrs[key]=value;}
  removeAttribute(key){delete this.attrs[key];}
  getBoundingClientRect(){return {left:0,top:0,width:this.clientWidth};}
  getContext(){return ctx;}
}
const element=key=>{if(!elements.has(key))elements.set(key,new Element());return elements.get(key);};
const rangeButtons=['7','30','90','all'].map(value=>{const button=new Element();button.dataset.turnRange=value;return button;});
function selectTurnRange(value){const button=rangeButtons.find(button=>button.dataset.turnRange===value);element('#turn-ranges').emit('click',{target:{closest:()=>button}});}
element('#embedded-data').textContent=embedded;
element('#turn-metric').value='total_chars';element('#turn-log').checked=true;
const context=vm.createContext({document:{querySelector:element,querySelectorAll:selector=>selector==='[data-turn-range]' ? rangeButtons : [],getElementById:id=>elements.get('#'+id),addEventListener(){}},
  window:{devicePixelRatio:2,addEventListener(){}},location:{hash:''},Intl,Date,Map,Set,Math,Number,Array,String,JSON,AbortSignal,
  ResizeObserver:class{observe(){}},setInterval(){},clearInterval(){},console});
vm.runInContext(script,context);
const evaluate=code=>vm.runInContext(code,context);
assert.equal(evaluate('offline'),false);
assert.equal(evaluate('page'),'overview');
assert.match(element('#turn-summary').innerHTML,/1\/5 人已导出/);
assert.equal(evaluate("turnSelection().points.every(p=>p.persona==='system')"),true,'missing real personas never get demo points');
assert.equal(evaluate('range'),'all');
assert.equal(evaluate('samplingDays'),5);
assert.equal(element('#sampling-value').textContent,'5 天');
assert.equal(evaluate('turnRange'),'all');
assert.equal(evaluate('turnSelection().start'),null);
assert.equal(element('#turn-radius-value').textContent,'3.2 px');
assert.equal(element('#turn-opacity-value').textContent,'75%');
assert.ok(labels.includes('00:00') && labels.includes('24:00'),'horizontal axis always covers the full 24 hours');
assert.match(element('#chart').innerHTML,/用户消息数（条／日）/);
assert.ok(labels.includes('双方总字数（字／轮） · 对数轴'));
evaluate('samplingDays=7;renderActivity()');
assert.match(element('#chart').innerHTML,/日均用户消息数（条／日）/);
evaluate('samplingDays=1;renderActivity()');
assert.equal(evaluate("turnHour('2026-07-01T11:30:00Z')"),11.5+1,'BST uses the date of the event');
assert.equal(evaluate("turnHour('2026-01-01T12:30:00Z')"),12.5,'winter uses GMT');
assert.equal(evaluate("turnHour('2026-07-01T23:00:00Z')"),0,'local midnight is 00, not 24');
assert.equal(evaluate("turnHour('2026-10-25T00:30:00Z')"),evaluate("turnHour('2026-10-25T01:30:00Z')"),'repeated autumn clock hour is overplotted');
for(const days of ['7','30','90']) {
  selectTurnRange(days);
  const cutoff=new Date(Date.parse(fixture.snapshot.turn_lengths.before_memory_day+'T12:00:00Z')-Number(days)*86400000).toISOString().slice(0,10);
  const expected=fixture.snapshot.turn_lengths.personas[0].points.filter(point=>point.memory_date>=cutoff && point.memory_date<fixture.snapshot.turn_lengths.before_memory_day).length;
  assert.equal(evaluate('turnDrawn.length'),expected,`${days}-day control selects the corresponding historical samples`);
  assert.equal(rangeButtons.find(button=>button.dataset.turnRange===days).attrs['aria-pressed'],'true');
}
selectTurnRange('30');
evaluate("range='7';renderActivity()");
assert.equal(evaluate('turnRange'),'30','daily-curve controls do not change the scatter date selection');
assert.equal(evaluate('turnDrawn.length'),evaluate('turnSelection().points.length'));
assert.ok(evaluate('turnDrawn.every(p=>Number.isFinite(p.x)&&Number.isFinite(p.y))'));
assert.equal(element('#turn-canvas').width,2000,'backing canvas uses device pixel ratio');
evaluate('showTurn(0)');
assert.match(element('#turn-tooltip').innerHTML,/用户 \+ 助手/);
assert.match(element('#turn-tooltip').innerHTML,/首条用户消息时间/);
element('#turn-canvas').emit('keydown',{key:'ArrowRight',preventDefault(){}});
assert.equal(evaluate('turnIndex'),1);
evaluate("visible=new Set(['pathway']);renderActivity()");
assert.equal(evaluate('turnDrawn.length'),0);
assert.match(element('#turn-summary').innerHTML,/当前筛选无样本/);
evaluate("visible=new Set(['system'])");selectTurnRange('all');
assert.equal(evaluate('turnDrawn.length'),expectedTotal);
const original=evaluate('JSON.stringify(data.turn_lengths)');
assert.ok(pointStyles.every(style=>style.radius===3.2 && style.opacity===.75));
pointStyles.length=0;
element('#turn-radius').emit('input',{target:{value:'1.2'}});
assert.equal(element('#turn-radius-value').textContent,'1.2 px');
assert.ok(pointStyles.length>0 && pointStyles.every(style=>style.radius===1.2));
pointStyles.length=0;
element('#turn-opacity').emit('input',{target:{value:'20'}});
assert.equal(element('#turn-opacity-value').textContent,'20%');
assert.ok(pointStyles.length>0 && pointStyles.every(style=>style.opacity===.2));
selectTurnRange('7');
assert.equal(evaluate('turnRadius'),1.2,'range changes retain the chosen point radius');
assert.equal(evaluate('turnOpacity'),.2,'range changes retain the chosen opacity');
element('#turn-metric').value='user_chars';element('#turn-metric').emit('change');
assert.ok(labels.includes('用户字数（字／轮） · 对数轴'));
element('#turn-log').checked=false;element('#turn-log').emit('change');
assert.ok(labels.includes('用户字数（字／轮）'));
element('#turn-metric').value='assistant_chars';element('#turn-metric').emit('change');
assert.ok(labels.includes('助手字数（字／轮）'));
assert.equal(evaluate('JSON.stringify(data.turn_lengths)'),original,'metric/scale switches never mutate the export');
const g=evaluate("turnGeometry([{timestamp:'2026-10-01T12:00:00Z',total_chars:0}],330,320,'total_chars',true)");
assert.ok(Number.isFinite(g.x('2026-10-01T12:00:00Z')));
assert.equal(g.y(0),g.bottom,'zero is representable even on log1p axis');
assert.equal(g.xHour(0),g.left);
assert.equal(g.xHour(24),g.right);
assert.equal(g.x('2026-07-01T11:30:00Z'),g.x('2026-01-01T12:30:00Z'),'same London clock time has identical x across different dates');
assert.ok(evaluate("turnDrawn.every(p=>p.x>=54 && p.x<=976)"));
element('#turn-wrap').clientWidth=330;evaluate('renderTurnScatter()');
assert.equal(element('#turn-canvas').width,660);
assert.equal(element('#turn-canvas').style.height,'320px');
element('#source-mode').emit('change',{target:{value:'demo'}});
assert.equal(evaluate('data.mode'),'demo');
assert.match(element('#turn-summary').innerHTML,/5\/5 人已导出/);
assert.match(element('#turn-summary').innerHTML,/合成示例/);
element('#source-mode').emit('change',{target:{value:'snapshot'}});
assert.ok(evaluate("turnDrawn.every(p=>p.point.persona==='system')"));
evaluate("document.getElementById('embedded-data').textContent=JSON.stringify({demo:data});source='demo'");
element('#source-mode').emit('change',{target:{value:'snapshot'}});
assert.equal(evaluate('data'),null);
assert.equal(evaluate('turnDrawn.length'),0,'failed source switch clears synthetic points');
assert.equal(element('#turn-tooltip').hidden,true);
assert.equal(element('#turn-quality').innerHTML,'');
element('#embedded-data').textContent=realEmbedded;
evaluate("source='snapshot';refresh();turnRange='all';visible=new Set(['system','pathway','coding','research','life'])");
const started=performance.now();evaluate('renderTurnScatter()');
const expectedAll=JSON.parse(realEmbedded).snapshot.turn_lengths.personas.reduce((sum,p)=>sum+p.points.length,0);
assert.equal(evaluate('turnDrawn.length'),expectedAll,'all five real exports are drawn');
console.log(JSON.stringify({checks:'passed',all_points:evaluate('turnDrawn.length'),canvas_logic_ms:+(performance.now()-started).toFixed(2),browser_visual_checked:false}));
