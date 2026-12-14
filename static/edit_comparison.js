function inputRoleLabel(a){return a.role==='template'?'模板 PPT':a.role==='reference'?'参考 PPT':a.role==='before'?'编辑前 PPT':a.role==='after'?'编辑后 PPT':'生成产物'}
function comparisonDeck(r,a,i,hidden=false){return `<section class="deck" ${hidden?'hidden':''} data-artifact-index="${a.apiIndex}"><div class="deckhead"><b>${inputRoleLabel(a)}</b><a href="/api/ppt/artifact/${r.id}/${a.apiIndex}">下载 PPT ↓ · ${(a.size/1048576).toFixed(1)} MB</a></div><div class="muted material-name" title="${esc(a.name)}">${esc(a.name)}</div><div class="deckbody" id="deck${i}"><span class="muted">正在准备幻灯片预览…</span></div><div class="pager"><button data-dir="-1" data-i="${i}" aria-label="上一张">←</button><input type="number" min="1" value="1" id="page${i}" aria-label="幻灯片页码"><span class="muted" id="pages${i}">/ —</span><button data-dir="1" data-i="${i}" aria-label="下一张">→</button></div></section>`}
function comparisonPanels(r,items){
  if(!items.length)return '<div class="empty">此记录没有可用的 PPT 产物</div>';
  if(r.task_type!=='edit')return `<div class="panels ${items.length===1?'single':''}">${items.map((a,i)=>comparisonDeck(r,a,i)).join('')}</div>`;
  const inputs=items.map((a,i)=>({a,i})).filter(x=>!['after','output'].includes(x.a.role)).sort((x,y)=>({before:0,template:1,reference:2}[x.a.role]??3)-({before:0,template:1,reference:2}[y.a.role]??3));
  const outputs=items.map((a,i)=>({a,i})).filter(x=>['after','output'].includes(x.a.role));
  const selector=inputs.length>1?`<label class="material-picker">编辑前材料 <select id="inputMaterial" aria-label="编辑前材料">${inputs.map(x=>`<option value="${x.i}">${inputRoleLabel(x.a)} · ${esc(x.a.name)}</option>`).join('')}</select></label>`:'';
  return `${selector?`<div class="comparison-material-controls">${selector}</div>`:''}<div class="panels comparison"><div class="comparison-column" id="beforeColumn">${inputs.map((x,n)=>comparisonDeck(r,x.a,x.i,n>0)).join('')||'<div class="empty">尚未找到对应的编辑前 PPT</div>'}</div><div class="comparison-column" id="afterColumn">${outputs.map(x=>comparisonDeck(r,x.a,x.i)).join('')}</div></div>`;
}
function setupComparison(items,v){
  const startDeck=i=>{if(items[i].previewStarted)return;items[i].previewStarted=true;poll(i,v)};
  items.forEach((a,i)=>{$('page'+i).onchange=e=>go(i,+e.target.value)});
  const picker=$('inputMaterial');
  if(picker){picker.onchange=()=>{const i=Number(picker.value);$('beforeColumn').querySelectorAll('.deck').forEach(el=>el.hidden=Number(el.dataset.artifactIndex)!==items[i].apiIndex);startDeck(i);if(items[i].pages)show(i)};}
  items.forEach((a,i)=>{if(!$('deck'+i).closest('.deck').hidden)startDeck(i)});
}
