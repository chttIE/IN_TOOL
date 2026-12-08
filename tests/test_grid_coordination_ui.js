const fs = require('fs'), vm = require('vm'), assert = require('assert');
const html = fs.readFileSync('IN_TOOL.tab/COORD.panel/GridCoordination.pushbutton/table.html', 'utf8');
const script = html.match(/<script>\s*([\s\S]*?)<\/script>/)[1];
class Element {
  constructor(tag) { this.tagName=tag; this.children=[]; this.attributes={}; this._text=''; this.value=''; this.className=''; this.disabled=false; }
  set textContent(v) { this._text=String(v); this.children=[]; }
  get textContent() { return this._text; }
  appendChild(el) { this.children.push(el); if(this.tagName==='select' && this.children.length===1) this.value=el.value; return el; }
  setAttribute(k,v) { this.attributes[k]=String(v); }
  getAttribute(k) { return this.attributes[k]; }
}
const ids={}; ['link','color','view','restore','head','body','status','count','scope','highlight'].forEach(id=>ids[id]=new Element(id==='link'?'select':'div')); ids.color.value='#ed7a24';
const document={getElementById:id=>ids[id],createElement:tag=>new Element(tag),querySelectorAll:()=>[],querySelector:q=>q==='[data-action="highlight"]'?ids.highlight:({addEventListener:()=>{}}),addEventListener:()=>{}};
const sent=[], data={links:[{id:'a',name:'A'},{id:'b',name:'B'}],default:'b',data:{a:[],b:[{workset:null,building:'',floor:'1',section:'A',name:'X',id:1},{workset:'',building:'',floor:'2',section:'A',name:'Y',id:2},{workset:null,building:'B',floor:'1',section:'B',name:'Z',id:3}]},view:{name:'План',template:'Шаблон',temporary:true,can_restore:true},capabilities:{b:{scope:{available:true,reason:'',parameter:'OLP_\u0428\u0438\u0444\u0440\u041c\u043e\u0434\u0435\u043b\u0438',values:['B']},columns:Object.fromEntries(['workset','building','floor','section','name','id'].map(c=>[c,{supported:true,reason:''}]))}}};
const ctx={document,window:{chrome:{webview:{postMessage:x=>sent.push(x)}},addEventListener:()=>{}},console}; vm.createContext(ctx); vm.runInContext(script.replace('__DATA__',JSON.stringify(data)),ctx);
assert.equal(ids.link.value,'b'); assert.equal(ids.head.children.length,6); assert.equal(ids.body.children.length,3); assert.match(ids.view.textContent,/План.*Шаблон/); assert.equal(ids.restore.disabled,false);
function toggle(col,index){const box=ids.head.children[col].children[1].children[1].children[1].children[index].children[0]; box.checked=true; box.onchange();}
// Sorted serialized values distinguish null and empty strings.
toggle(0,1); toggle(1,0); assert.equal(ids.body.children.length,1); assert.strictEqual(ctx.selected('workset')[0],null); assert.strictEqual(ctx.selected('building')[0],'');
ctx.request('apply','workset'); assert.equal(JSON.stringify(sent.pop()),JSON.stringify({action:'apply',link:'b',column:'workset',values:[null]})); assert.equal(ids.restore.disabled,true);
ctx.gridReply({message:'Ошибка',error:true,view:{name:'Другой',temporary:false,can_restore:false}}); assert.match(ids.status.className,/gc-error/); assert.equal(ids.restore.disabled,true); assert.match(ids.view.textContent,/Другой/);
ctx.highlight(); const h=sent.pop(); assert.equal(h.action,'highlight'); assert.equal(h.color,'#ED7A24'); assert.equal(Object.keys(h.selected).length,6); assert.equal(JSON.stringify(h.selected.workset),'[null]'); assert.equal(JSON.stringify(h.selected.building),'[""]');
ctx.gridReply({message:'Готово',view:{name:'План',can_restore:true}}); assert.equal(ids.restore.disabled,false); assert.doesNotMatch(ids.status.className,/gc-error/); ctx.resetFilters(); assert.equal(ids.body.children.length,3); assert.equal(ctx.selected('workset').length,0);
ctx.gridReply({view:null}); assert.equal(ids.restore.disabled,true); assert.equal(ids.view.textContent,'Вид: —'); assert.equal(ids.view.children.length,0);
ctx.state.capabilities.b.columns.workset={supported:false,reason:'Table only'}; ctx.renderHead();
assert.equal(ids.head.children[0].children[2].disabled,true); assert.equal(ids.head.children[0].children[2].title,'Table only');
assert.equal(ids.highlight.disabled,false); toggle(0,1); assert.equal(ids.highlight.disabled,true); assert.equal(ids.highlight.title,'Table only');
ctx.resetFilters(); assert.equal(ids.highlight.disabled,false);
ctx.state.capabilities.b.scope={available:false,reason:'Collision',parameter:'model',values:['B']}; ctx.renderHead(); assert.match(ids.scope.textContent,/Collision/); assert.equal(ids.highlight.disabled,true); assert.equal(ids.head.children[1].children[2].disabled,true);
delete ctx.state.capabilities.b; ctx.renderHead(); assert.equal(ids.highlight.disabled,true);
for (const name of ['icon.png','icon.dark.png']) { const png=fs.readFileSync('IN_TOOL.tab/COORD.panel/GridCoordination.pushbutton/'+name); assert.equal(png.readUInt32BE(16),96); assert.equal(png.readUInt32BE(20),96); }
ctx.request('restore'); assert.equal(JSON.stringify(sent.pop()),'{"action":"restore"}');
console.log('Grid Coordination UI smoke test passed');
