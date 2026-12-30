const fs=require('node:fs');
const path=require('node:path');
const os=require('node:os');
const assert=require('node:assert/strict');
let playwright;
try { playwright=require('playwright'); } catch { playwright=require(path.join(path.dirname(path.dirname(process.execPath)),'node_modules','playwright')); }
const {chromium}=playwright;
const html=fs.readFileSync(path.join(__dirname,'..','IN_TOOL.tab','COORD.panel','WhoDidThat.pushbutton','inspector.html'),'utf8');
const fixture={documentKey:'synthetic',rootIds:[],selectedIds:[],elements:[],previews:{}};
for(let i=1;i<=75;i++){
 const id=String(1000+i),type=i%3, family=type<2?'f1':'f2';
 fixture.rootIds.push(id); fixture.selectedIds.push(id);
 fixture.elements.push({id,name:type===2?'Соединительная деталь':'400_Сталь (ВГП DN15…DN40, ЭС DN50…DN250)',familyName:family==='f1'?'Стальные трубы':'Соединительные детали',familyKey:family,typeId:String(type+10),typeName:['DN20','DN40','Отвод 45°'][type],category:family==='f1'?'Трубы':'Соединительные детали трубопроводов',nestedIds:i===1?['2001','2002']:[],auth:{creator:'QA',owner:'',last:'QA'},instance:[{key:'instance:diameter',name:'Диаметр QA',state:'value',storage:'String',token:['DN20','DN40','Отвод'][type],value:['DN20','DN40','Отвод'][type],origin:'shared',readonly:i%2===0},{key:'instance:length',name:'Длина QA',state:'value',storage:'String',token:'3 м',value:'3 м',origin:'system',readonly:false},{key:'instance:code',name:'Код проекта QA',state:'value',storage:'String',token:'OLP',value:'OLP',origin:'project',readonly:false},{key:'instance:family',name:'Ширина семейства QA',state:'value',storage:'String',token:'1200',value:'1200',origin:'family',readonly:false},{key:'instance:other',name:'Прочее QA',state:'value',storage:'String',token:'Значение',value:'Значение',origin:'other',readonly:false}],type:[]});
}
for(let i=1;i<=2;i++)fixture.elements.push({id:String(2000+i),name:'Общая вложенная деталь '+i,familyName:'Общая деталь',familyKey:'nested',typeId:'20',typeName:'Размер A',category:'Обобщённые модели',nestedIds:[],auth:{creator:'QA'},instance:[],type:[]});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'});
 const page=await browser.newPage({viewport:{width:1120,height:735}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 try{
  const preview=await page.evaluate(()=>{const canvas=document.createElement('canvas');canvas.width=canvas.height=64;const c=canvas.getContext('2d');c.fillStyle='#f6f9fc';c.fillRect(0,0,64,64);c.fillStyle='#92a9ba';c.fillRect(21,8,22,44);c.strokeStyle='#4b677a';c.lineWidth=2;c.strokeRect(21,8,22,44);c.beginPath();c.ellipse(32,8,11,4,0,0,Math.PI*2);c.fillStyle='#cbd8e2';c.fill();c.stroke();return canvas.toDataURL('image/png');});
  fixture.previews={'10':preview,'11':preview,'20':preview};
  fixture.typeRows={'11':[{key:'type:diameter',name:'Диаметр типа QA',state:'value',storage:'String',token:'DN40',value:'DN40',origin:'system',readonly:true}]};
  await page.setContent(html.replace('__DATA__',JSON.stringify(fixture)));await page.locator('#items .item').first().waitFor();await page.evaluate(()=>window.inspectorReply({auto_refresh:true}));
  const out=process.env.QP_QA_DIR||os.tmpdir();fs.mkdirSync(out,{recursive:true});
  assert.equal(await page.locator('#instances').isChecked(),true);
  assert.equal(await page.locator('#items .item').count(),75);
  assert.equal(await page.locator('#count').textContent(),'75 / 77');
  assert.equal(await page.locator('.toolbar').count(),0);assert.equal(await page.locator('#auto').isChecked(),true);
  await page.locator('#clear').click();await page.locator('#all').click();assert.equal(await page.locator('#count').textContent(),'75 / 77','select visible excludes collapsed Shared children');
  const left=await page.locator('.sidebar').boundingBox(),head=await page.locator('.sidehead').boundingBox(),list=await page.locator('#items').boundingBox(),foot=await page.locator('.sidefoot').boundingBox();
  assert(left.width>=400 && list.y>=head.y+head.height && foot.y>=list.y+list.height-1 && foot.y+foot.height<=735);
  await page.locator('#items .item').first().click();await page.screenshot({path:path.join(out,'quick-properties-collapsed-QA.png')});
  const first=page.locator('#items .item').first();await first.getByRole('button',{name:'Развернуть Общие вложенные · 2'}).click();assert.equal(await page.locator('#items .item').count(),77);
  await page.locator('#items .item').nth(1).click();assert.equal(await page.locator('#count').textContent(),'1 / 77');
  await page.locator('#instances').uncheck();assert.equal(await page.locator('#items .item').count(),7);assert.equal(await page.locator('#count').textContent(),'1 / 77');
  await page.locator('#items .item').filter({hasText:'DN40'}).getByRole('button',{name:'Свернуть Общие вложенные · 2'}).click();assert.equal(await page.locator('#items .item').count(),5);
  await page.locator('#items .item').filter({hasText:'DN40'}).click();assert.equal(await page.locator('#count').textContent(),'25 / 77');
  await page.locator('#propsTab').click();assert.equal(await page.locator('#content').getByText('Диаметр типа QA',{exact:true}).isVisible(),true);await page.locator('#authTab').click();
  await page.locator('#items .item').filter({hasText:'DN40'}).getByRole('button',{name:'Развернуть Общие вложенные · 2'}).click();assert.equal(await page.locator('#items .item').count(),7);
  const nested=page.locator('#items .item').filter({hasText:'Размер A'});await nested.click();assert.equal(await page.locator('#count').textContent(),'2 / 77');
  await page.locator('#all').click();assert.equal(await page.locator('#count').textContent(),'77 / 77');
  await page.locator('#clear').click();assert.equal(await page.locator('#count').textContent(),'0 / 77');
  // Partial preview delivery does not rebuild the list or change selection.
  await page.evaluate(value=>window.inspectorReply({previews:{'12':value}}),preview);
  const image=page.locator('img[data-preview-type="12"]').first();assert.equal(await image.evaluate(node=>node.hidden),false);
  await page.locator('#instances').check();await page.locator('#items .item').first().click();await page.screenshot({path:path.join(out,'quick-properties-instances-QA.png')});
  await page.locator('#instances').uncheck();await page.locator('#items .item').filter({hasText:'DN40'}).click();await page.screenshot({path:path.join(out,'quick-properties-grouped-QA.png')});
  // Combined searches and filters must preserve comparison scope and focus.
  await page.locator('#items .item.family').filter({hasText:'Стальные трубы'}).click();assert.equal(await page.locator('#count').textContent(),'50 / 77');
  await page.locator('#elementSearch').fill('Общая вложенная деталь 2');await page.waitForFunction(()=>document.getElementById('elementMatches').textContent.includes('Найдено: 1'));
  assert.equal(await page.locator('#count').textContent(),'50 / 77');assert.equal(await page.locator('#items .item').count(),4);assert.match(await page.locator('#elementMatches').textContent(),/Скрыто выбранных: 49/);
  assert.equal(await page.evaluate(()=>document.activeElement.id),'elementSearch');
  await page.screenshot({path:path.join(out,'quick-properties-element-search-QA.png')});
  await page.locator('#clear').click();await page.locator('#all').click();assert.equal(await page.locator('#count').textContent(),'1 / 77');
  await page.locator('#clearElementSearch').click();assert.equal(await page.locator('#count').textContent(),'1 / 77');
  await page.locator('#items .item.family').filter({hasText:'Стальные трубы'}).click();assert.equal(await page.locator('#count').textContent(),'50 / 77');
  await page.locator('#propsTab').click();assert.equal(await page.locator('#filterReadonly').isChecked(),false);for(const id of ['Shared','System','Project','Family','Other'])assert.equal(await page.locator('#filter'+id).isChecked(),true);
  await page.locator('#propertySearch').fill('DN40');await page.locator('#filterSystem').uncheck();await page.locator('#filterProject').uncheck();await page.locator('#filterOther').uncheck();await page.locator('#filterFamily').uncheck();await page.locator('#filterReadonly').check();
  await page.locator('#content').getByText('Диаметр QA',{exact:true}).waitFor();assert.equal(await page.locator('#content').getByText('Код проекта QA',{exact:true}).count(),0);assert.equal(await page.locator('#content').getByText('Диаметр типа QA',{exact:true}).count(),0);
  assert.match(await page.locator('#content').innerText(),/Только чтение: 24\/50/);assert.equal(await page.locator('#count').textContent(),'50 / 77');
  await page.locator('#content summary').first().click();assert.match(await page.locator('#content .variants').first().innerText(),/DN20/);assert.match(await page.locator('#content .variants').first().innerText(),/DN40/);
  await page.screenshot({path:path.join(out,'quick-properties-property-search-QA.png')});
  await page.locator('#authTab').click();assert.equal(await page.locator('#propertyToolbar').isVisible(),false);assert.equal(await page.locator('#content').getByText('Создатель',{exact:true}).isVisible(),true);
  await page.locator('#propsTab').click();assert.equal(await page.locator('#propertySearch').inputValue(),'DN40');assert.equal(await page.locator('#filterReadonly').isChecked(),true);
  await page.locator('#clearPropertySearch').click();assert.equal(await page.locator('#propertySearch').inputValue(),'');assert.equal(await page.evaluate(()=>document.activeElement.id),'propertySearch');
  await page.locator('#filterShared').uncheck();await page.locator('#filterFamily').check();await page.locator('#filterReadonly').uncheck();
  assert.equal(await page.locator('#content').getByText('Ширина семейства QA',{exact:true}).isVisible(),true);assert.equal(await page.locator('#content').getByText('Диаметр QA',{exact:true}).count(),0);
  const leftHead=await page.locator('.sidehead-row').boundingBox(),rightHead=await page.locator('.mainhead').boundingBox(),leftSearch=await page.locator('.sidehead .searchbox').boundingBox(),rightSearch=await page.locator('.property-toolbar .searchbox').boundingBox();
  assert(Math.abs(leftHead.y-rightHead.y)<=1 && Math.abs(leftHead.height-rightHead.height)<=1,JSON.stringify({leftHead,rightHead}));
  assert(Math.abs(leftSearch.y-rightSearch.y)<=1 && Math.abs(leftSearch.height-rightSearch.height)<=1,JSON.stringify({leftSearch,rightSearch}));
  assert.match(await page.locator('#items .item.family').first().innerText(),/Соединительные детали/);
  await page.screenshot({path:path.join(out,'quick-properties-family-sort-QA.png')});
  await page.locator('#sortName').click();assert.match(await page.locator('#sortName').getAttribute('aria-label'),/Я–А/);assert.match(await page.locator('#items .item.family').first().innerText(),/Стальные трубы/);assert.equal(await page.locator('#count').textContent(),'50 / 77');
  await page.locator('#sortName').click();assert.match(await page.locator('#items .item.family').first().innerText(),/Соединительные детали/);
  await page.setViewportSize({width:560,height:800});assert.equal(await page.locator('#instances').isVisible(),true);assert.equal(await page.locator('#clear').isVisible(),true);
  assert.deepEqual(errors,[]);
  console.log('PASS Quick Properties Chromium: 75 roots + 2 Shared, visible selection, thumbnails, compact header/footer, grouping, independent searches, mixed readonly and origins including family, natural sorting, header alignment, narrow viewport. Synthetic screenshots: '+out);
 }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1;});
