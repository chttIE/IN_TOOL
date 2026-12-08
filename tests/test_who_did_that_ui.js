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
