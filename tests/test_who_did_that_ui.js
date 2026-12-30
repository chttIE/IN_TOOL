const fs = require('fs');
const assert = require('assert');
const vm = require('vm');
const html = fs.readFileSync('IN_TOOL.tab/COORD.panel/WhoDidThat.pushbutton/inspector.html','utf8');
const source = html.slice(html.indexOf('function aggregate('), html.indexOf('\nfunction chosen('));
const aggregate = vm.runInNewContext('(' + source + ')');
const row = (key, name, token, value, state='value') => ({key,name,token,value,state,storage:'String'});
const elements = [{id:'9007199254740993',name:'Ось А',instance:[row('a','Имя','a','одинаково'),row('b','Общий','yes','Да')]},
                  {id:'2',name:'Ось Б',instance:[row('a','Имя','b','одинаково'),row('b','Общий','yes','Да'),row('c','Имя','','')] }];
let rows=aggregate(elements,'instance');
assert.equal(rows.find(r=>r.key==='a').same,false);
assert.equal(rows.find(r=>r.key==='a').ambiguous,true);
assert.equal(rows.find(r=>r.key==='b').same,true);
assert.equal(rows.find(r=>r.key==='c').rows[0],null);
assert.equal(aggregate([elements[0]],'instance').find(r=>r.key==='a').same,true);
assert.equal(aggregate([{instance:[row('a','__proto__','1','1'),row('b','constructor','2','2')]}],'instance').length,2);
assert(html.includes("item.name+' (ID '+item.id+'): '+text"));
const wire = html.match(/window\.chrome\.webview\.postMessage\((JSON\.stringify\(\{action:'refresh'\}\))\)/);
assert(wire);
let sent;
vm.runInNewContext('chrome.webview.postMessage(' + wire[1] + ')', {chrome:{webview:{postMessage:value => sent=value}}});
assert.equal(typeof sent, 'string');
assert.deepStrictEqual(JSON.parse(sent), {action:'refresh'});
const child = require('child_process').spawnSync('python', ['-m', 'unittest', 'tests.test_who_did_that.InspectorTests.test_wire_message'], {encoding:'utf8', env:{...process.env, WHO_WIRE_MESSAGE:sent}});
assert.equal(child.status, 0, child.stderr);

// Exercise the real popup handlers with a minimal event target, including focus
// returning from the scrollable variant list after Escape.
const variantsSource = html.slice(html.indexOf('function variants('), html.indexOf('\nfunction table('));
function fakeElement(tag) {
  return {tag, children:[], handlers:{}, style:{}, offsetWidth:240, offsetHeight:120,
    appendChild(n){this.children.push(n); n.parent=this;},
    addEventListener(type, cb){this.handlers[type]=cb;},
    contains(n){return n===this || this.children.includes(n);},
    getBoundingClientRect(){return {left:20,bottom:40};},
    focus(){documentMock.activeElement=this; if(this.parent && this.parent.handlers.focusin) this.parent.handlers.focusin({});}};
}
const documentMock = {activeElement:null};
const popupContext = {el:(tag)=>fakeElement(tag), display:r=>r.value, document:documentMock,
  window:{innerWidth:800,innerHeight:600}};
const showVariants = vm.runInNewContext('(' + variantsSource + ')', popupContext);
const cell=fakeElement('td');
showVariants(cell,{rows:[row('a','Имя','a','A'),row('a','Имя','b','B')]},elements);
const details=cell.children[0], summary=details.children[0], list=details.children[1];
details.handlers.mouseenter({});
summary.focus();
let prevented=false;
summary.handlers.click({preventDefault(){prevented=true;}});
assert(prevented && details.open, 'first click must keep variants open');
documentMock.activeElement=list;
details.handlers.keydown({key:'Escape'});
assert.equal(documentMock.activeElement, summary);
assert.equal(details.open, false, 'Escape must close even when focus moves back to summary');

console.log('WhoDidThat aggregation and popup checks passed');
const markupIds = ['items','count','content','authTab','propsTab','all','clear','refresh','auto','instances','status','elementSearch','clearElementSearch','elementMatches','propertySearch','clearPropertySearch','propertyMatches','propertyToolbar','filterReadonly','filterShared','filterSystem','filterProject','filterFamily','filterOther','sortName'];
const nodes = {};
let active, messages=[];
class Node {
  constructor(tag){this.tag=tag;this.children=[];this.handlers={};this.attributes={};this.style={setProperty(){}};this._text='';}
  set textContent(value){this._text=value;this.children=[];}
  get textContent(){return this._text;}
  get firstChild(){return this.children[0];}
  appendChild(child){this.children.push(child);child.parent=this;}
  setAttribute(key,value){this.attributes[key]=value;}
  addEventListener(key,handler){this.handlers[key]=handler;}
  focus(){active=this;}
}
markupIds.forEach(id=>nodes[id]=new Node('div'));
nodes.instances.checked=true;['Shared','System','Project','Family','Other'].forEach(key=>nodes['filter'+key].checked=true);nodes.elementSearch.value='';nodes.propertySearch.value='';
const dom={createElement:tag=>new Node(tag),getElementById:id=>nodes[id],querySelectorAll:selector=>selector.includes('img')?[]:nodes.items.children};
const fixture={documentKey:'doc',snapshotToken:'initial',elements:[1,2,3].map(id=>({id:String(id),name:'E'+id,selectableInRevit:true,auth:{},instance:[],type:[]}))};
const script=html.slice(html.indexOf('<script>')+8,html.indexOf('</script>')).replace('__DATA__',JSON.stringify(fixture));
const ctx={document:dom,window:{chrome:{webview:{postMessage:value=>messages.push(value)}},setTimeout:cb=>{cb();return 0;},clearTimeout(){}}};
vm.runInNewContext(script,ctx);
assert.equal((html.match(/type="checkbox"/g)||[]).length,8);
assert(html.includes('title="Выбрать видимые" aria-label="Выбрать видимые"'));
assert(html.includes('title="Снять выбор" aria-label="Снять выбор"'));
assert(html.includes('background:#fff0dd'));
const click=(i,options={})=>nodes.items.children[i].handlers.click(options);
assert.equal(nodes.count.textContent,'1 / 3');assert.equal(nodes.items.children[0].attributes['aria-selected'],'true');
const stableRow=nodes.items.children[1];click(1);assert.equal(nodes.items.children[1],stableRow);stableRow.handlers.dblclick({});assert.deepStrictEqual(JSON.parse(messages.pop()),{action:'select_element',snapshotToken:'initial',id:'2'});
ctx.window.inspectorReply({data:{...fixture,snapshotToken:'same'}});assert.equal(nodes.items.children[1].attributes['aria-selected'],'true');assert.equal(nodes.count.textContent,'1 / 3');
click(0); assert.equal(nodes.count.textContent,'1 / 3');
click(2,{ctrlKey:true}); assert.equal(nodes.count.textContent,'2 / 3');
click(0,{shiftKey:true}); assert.equal(nodes.count.textContent,'3 / 3');
assert.equal(nodes.items.children[1].attributes['aria-selected'],'true');
assert.equal(active,nodes.items.children[0]);
nodes.items.children[0].handlers.keydown({key:'ArrowDown',preventDefault(){}});
assert.equal(active,nodes.items.children[1]);
active.handlers.keydown({key:' ',ctrlKey:true,preventDefault(){}});
assert.equal(nodes.count.textContent,'2 / 3');
assert.equal(active,nodes.items.children[1]);
nodes.clear.onclick(); assert.equal(nodes.count.textContent,'0 / 3');
nodes.all.onclick(); assert.equal(nodes.count.textContent,'3 / 3');
nodes.auto.checked=true; nodes.auto.onchange();
const autoWire=messages.pop();
assert.deepStrictEqual(JSON.parse(autoWire),{action:'auto_refresh',enabled:true});
const autoChild=require('child_process').spawnSync('python',['-m','unittest','tests.test_who_did_that.InspectorTests.test_auto_wire_message'],{encoding:'utf8',env:{...process.env,WHO_AUTO_WIRE_MESSAGE:autoWire}});
assert.equal(autoChild.status,0,autoChild.stderr);
ctx.window.inspectorReply({auto_refresh:false}); assert.equal(nodes.auto.checked,false);
ctx.window.inspectorReply({status:'Ошибка',error:true}); assert.equal(nodes.status.textContent,'Ошибка'); assert.match(nodes.refresh.className,/warning/);
ctx.window.inspectorReply({status:''}); assert.equal(nodes.status.textContent,''); assert.equal(nodes.refresh.className,'iconbutton');

ctx.window.inspectorReply({auto_refresh:true}); assert.equal(nodes.auto.checked,true);
ctx.window.inspectorReply({auto_refresh:false}); assert.equal(nodes.auto.checked,false);

// Family/type grouping and the collapsed Shared child branch preserve IDs.
const groupedFixture={documentKey:'doc2',rootIds:['a','b','c'],selectedIds:['a','b','c'],elements:[
 {id:'a',name:'A',familyKey:'f',familyName:'Family',typeId:'10',typeName:'40',nestedIds:['n']},
 {id:'b',name:'B',familyKey:'f',familyName:'Family',typeId:'10',typeName:'40',nestedIds:[]},
 {id:'c',name:'C',familyKey:'f',familyName:'Family',typeId:'11',typeName:'50',nestedIds:[]},
 {id:'n',name:'Nested',familyKey:'nf',familyName:'Shared',typeId:'20',typeName:'N',nestedIds:[]}
]};
ctx.window.inspectorReply({data:groupedFixture});
assert.equal(nodes.items.children.length,3);
assert.equal(nodes.count.textContent,'1 / 4');
assert.equal(nodes.items.children[0].attributes['aria-expanded'],'false');
nodes.items.children[0].children[0].onclick({stopPropagation(){}});
assert.equal(nodes.items.children.length,4);
assert.equal(nodes.items.children[1].attributes['aria-level'],'2');
click(1); assert.equal(nodes.count.textContent,'1 / 4');
nodes.instances.checked=false;nodes.instances.onchange();
assert.equal(nodes.count.textContent,'1 / 4');
assert.equal(nodes.items.children.length,5); // selected nested opens its ancestor in grouped mode
nodes.items.children[1].children[0].onclick({stopPropagation(){}});
assert.equal(nodes.items.children.length,3); // family, type 40, type 50
click(1);assert.equal(nodes.count.textContent,'2 / 4');
click(2,{ctrlKey:true});assert.equal(nodes.count.textContent,'3 / 4');
assert.equal(nodes.items.children[0].attributes['aria-selected'],'true');
nodes.items.children[1].children[0].onclick({stopPropagation(){}});
assert.equal(nodes.items.children.length,5); // nested family + nested type
assert.equal(nodes.items.children[3].attributes['aria-level'],'4');
click(3);assert.equal(nodes.count.textContent,'1 / 4');
nodes.all.onclick();assert.equal(nodes.count.textContent,'4 / 4');
nodes.clear.onclick();assert.equal(nodes.count.textContent,'0 / 4');
nodes.instances.checked=true;nodes.instances.onchange();assert.equal(nodes.items.children.length,4);
console.log('Quick Properties grouping, Shared branch and exact selection passed');

// Search exposes the matching shared child and its parent context, but no other
// roots. Filtering alone must not alter selection; select-visible picks matches.
nodes.clear.onclick();nodes.elementSearch.value='Nested';nodes.elementSearch.oninput();
assert.equal(nodes.items.children.length,2);
assert.equal(nodes.elementMatches.textContent,'Найдено: 1');
assert.equal(nodes.count.textContent,'0 / 4');
nodes.all.onclick();assert.equal(nodes.count.textContent,'1 / 4');
nodes.instances.checked=false;nodes.instances.onchange();assert.equal(nodes.items.children.length,4);
assert.equal(nodes.count.textContent,'1 / 4');nodes.clearElementSearch.onclick();assert.equal(nodes.count.textContent,'1 / 4');
assert.equal(active,nodes.elementSearch);
const selectedChild={...groupedFixture,documentKey:'doc3',selectedIds:['a','n']};
nodes.instances.checked=true;nodes.instances.onchange();ctx.window.inspectorReply({data:selectedChild});
assert.equal(nodes.items.children.length,3,'initial snapshot selects root only and keeps nested branch collapsed');
assert.equal(nodes.count.textContent,'1 / 4');
nodes.instances.checked=false;nodes.instances.onchange();ctx.window.inspectorReply({data:{...groupedFixture,documentKey:'doc4'}});
assert.equal(nodes.count.textContent,'1 / 4','grouped first type selects one concrete instance');
assert.equal(nodes.items.children[0].attributes['aria-selected'],'false');const noGroupMessage=messages.length;nodes.items.children[1].handlers.dblclick({});assert.equal(messages.length,noGroupMessage);
nodes.instances.checked=true;nodes.instances.onchange();assert.equal(nodes.items.children[0].attributes['aria-selected'],'true');
// Readonly is any available readonly instance, origins OR, then value/name AND.
const variantsRows=aggregate([{instance:[{...row('shared','Размер','20','DN20'),readonly:true,origin:'shared'},{...row('system','Длина','10','10'),origin:'system'}]},
 {instance:[{...row('shared','Размер','40','DN40'),readonly:false,origin:'shared'},{...row('project','Код','x','QA'),origin:'project'}]}],'instance');
const mixed=variantsRows.find(r=>r.key==='shared');assert.equal(mixed.readonlyCount,1);assert.equal(mixed.presentCount,2);
const filter=ctx.window.inspectorFilterProperties;
assert.equal(filter(variantsRows,'размер dn40',{shared:true},true).length,1);
assert.equal(filter(variantsRows,'dn20',{system:true},false).length,0);
assert.equal(filter(variantsRows,'разные значения',{shared:true},false).length,1);
assert.equal(filter(variantsRows,'',{shared:true,system:true,project:true},true).length,1);
console.log('Quick Properties independent searches and origin/readonly filters passed');

// Russian natural sorting is sibling-local and stable by exact ID with an
// ascending-by-default reversible control. Shift follows the displayed rows.
const sortedFixture={documentKey:'sort',rootIds:['30','20','10','2'],selectedIds:['30','20','10','2'],elements:[
 {id:'30',name:'Труба 10',familyKey:'f10',familyName:'Семейство 10',typeId:'30',typeName:'Тип 10',nestedIds:['52','51']},
 {id:'20',name:'Труба 2',familyKey:'f2',familyName:'Семейство 2',typeId:'20',typeName:'Тип 10',nestedIds:[]},
 {id:'10',name:'Труба 2',familyKey:'f2',familyName:'Семейство 2',typeId:'10',typeName:'Тип 2',nestedIds:[]},
 {id:'2',name:'Арматура',familyKey:'f1',familyName:'Арматура',typeId:'2',typeName:'Тип',nestedIds:[]},
 {id:'52',name:'Вложение 10',familyKey:'nf',familyName:'Вложение',typeId:'52',typeName:'Тип 10',nestedIds:[]},
 {id:'51',name:'Вложение 2',familyKey:'nf',familyName:'Вложение',typeId:'51',typeName:'Тип 2',nestedIds:[]}
]};
const ids=rows=>Array.from(rows.map(row=>String(row.ids[0])));
assert.deepStrictEqual(ids(ctx.window.inspectorRows(sortedFixture,true,{},'',undefined,true)),['2','10','20','30']);
assert.deepStrictEqual(ids(ctx.window.inspectorRows(sortedFixture,true,{'instance:30':true},'',undefined,true)),['2','10','20','30','51','52']);
assert.deepStrictEqual(ids(ctx.window.inspectorRows(sortedFixture,true,{'instance:30':true},'',undefined,false)),['30','52','51','10','20','2']);
const groupedNames=rows=>Array.from(rows.map(row=>row.name));
assert.deepStrictEqual(groupedNames(ctx.window.inspectorRows(sortedFixture,false,{},'',undefined,true)),['Арматура','Тип','Семейство 2','Тип 2','Тип 10','Семейство 10','Тип 10']);
ctx.window.inspectorReply({data:sortedFixture});assert.equal(nodes.items.children.length,4);
click(0);click(2,{shiftKey:true});assert.equal(nodes.count.textContent,'3 / 6');
nodes.sortName.onclick();assert.equal(nodes.count.textContent,'3 / 6');assert.equal(nodes.items.children[0].attributes['aria-selected'],'false');
click(0);click(2,{shiftKey:true});assert.equal(nodes.count.textContent,'3 / 6');
nodes.sortName.onclick();assert.equal(nodes.items.children[0].attributes['aria-selected'],'false');
const familyRows=aggregate([{instance:[{...row('family','Глубина','10','10'),origin:'family',readonly:true},{...row('other','Неизвестный','10','10'),origin:'other'}]}],'instance');
assert.equal(filter(familyRows,'10',{family:true},true).length,1);assert.equal(filter(familyRows,'10',{other:true},true).length,0);
console.log('Quick Properties natural sorting and family parameter filter passed');
