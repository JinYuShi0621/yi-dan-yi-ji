const quantityInputs = Array.from(document.querySelectorAll('[data-price]'));
const total = document.querySelector('[data-total]');
if (total) {
  function updateTotal() {
    const cents = quantityInputs.reduce((sum, input) => {
      const quantity = Number(input.value);
      return sum + (Number.isInteger(quantity) && quantity > 0 ? quantity * Number(input.dataset.price) : 0);
    }, 0);
    total.value = '¥' + (cents / 100).toFixed(2);
  }
  quantityInputs.forEach(input => input.addEventListener('input', updateTotal));
  updateTotal();
}
document.querySelectorAll('[data-confirm]').forEach(button => {
  button.addEventListener('click', event => {
    if (!window.confirm(button.dataset.confirm)) event.preventDefault();
  });
});

const $=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)];
all('[data-login]').forEach(b=>b.onclick=()=>{
  $('[name=login_name]').value=b.dataset.login;
  $('[name=password]').value='DemoOnly2026';
});
all('[data-note]').forEach(b=>b.onclick=()=>{ $('[name=opinion]').value=b.innerText; });
all('[data-copy]').forEach(b=>b.onclick=async()=>{
  try {await navigator.clipboard.writeText($(b.dataset.copy).innerText); b.innerText='已复制 ✓';}
  catch {b.innerText='请手动复制上方内容';}
});
all('[data-d]').forEach(b=>b.onclick=()=>{
  const input=b.parentNode.querySelector('input');
  input.stepUp(Number(b.dataset.d));
  input.dispatchEvent(new Event('input',{bubbles:true}));
});
if(total){
  const hint=$('#hint'), [low,high,max]=hint.dataset.range.split(',').map(Number);
  function summary(){
    const qty=quantityInputs.reduce((n,v)=>n+Number(v.value),0);
    const amount=Number(total.value.slice(1)), paid=$('[name=paid]');
    $('#pieces').innerText=qty+' 件';
    const ratio=Math.round(Number(paid.value)*100)*100;
    const base=Math.round(amount*100);
    hint.innerText=qty>max?'件数超过活动上限，将进入重点审核。':
      (paid.value && (ratio<base*low || ratio>base*high))?'金额超出活动范围，请核对实付金额。':'';
    quantityInputs[0].setCustomValidity(qty?'':'请至少选择一件商品');
  }
  $('form.columns').addEventListener('input',summary);
  summary();
}
all('.drop').forEach(box=>{
  const file=box.querySelector('input'), img=box.querySelector('img');
  box.ondragover=e=>e.preventDefault();
  box.ondrop=e=>{e.preventDefault();file.files=e.dataTransfer.files;file.onchange();};
  file.onchange=()=>{
    const f=file.files[0];
    if(img.src) URL.revokeObjectURL(img.src);
    img.hidden=true;
    file.setCustomValidity('');
    if(!f) return;
    if(file.files.length>1 || !['image/png','image/jpeg'].includes(f.type)|| f.size>10485760){
      file.setCustomValidity('请选择一张不超过 10 MB 的 PNG 或 JPG 图片'); file.reportValidity();return;
    }
    img.src=URL.createObjectURL(f); img.hidden=false;
  };
});
if($('#search')){
  let filter='全部';
  function refresh(){
    const rows=all('tr[data-state]');
    rows.forEach(r=>r.hidden=(filter!='全部' && r.dataset.state!=filter) || !r.dataset.end.includes($('#search').value.trim()));
    $('#none').hidden=rows.some(r=>!r.hidden);
  }
  $('#search').oninput=refresh;
  all('[data-filter]').forEach(b=>b.onclick=()=>{
    filter=b.dataset.filter;
    all('[data-filter]').forEach(btn=>btn.classList.toggle('secondary',btn!=b));
    refresh();
  });
}
if($('#trend')){
  const data=JSON.parse($('#trend').dataset.values);
  if(data.length){
    const max=Math.max(...data.map(v=>v[1])), step=Math.ceil(max/4);
    let svg='<defs><linearGradient id="fade" x2="0" y2="1"><stop stop-color="#5285ff" stop-opacity=".36"/><stop offset="1" stop-color="#5285ff" stop-opacity=".01"/></linearGradient></defs>';
    for(let i=0;i<5;i++){
      const y=212-i*46;
      svg+='<path stroke="#e4eaf5" stroke-dasharray="5 4" d="M44 '+y+'H675"/><text x="19" y="'+(y+4)+'">'+i*step+'</text>';
    }
    const points=data.map(([date,n],i)=>[data.length===1?355:44+i*631/(data.length-1),212-n*46/step]);
    const path='M'+points.join(' L');
    svg+='<path fill="url(#fade)" d="'+path+'V212H44Z"/><path fill="none" stroke="#3966ef" stroke-linejoin="round" stroke-width="3.5" d="'+path+'"/>';
    points.forEach(([x,y],i)=>{
      svg+='<circle cx="'+x+'" cy="'+y+'" r="5" fill="white" stroke="#3966ef" stroke-width="3"><title>'+data[i][0]+' · '+data[i][1]+' 单</title></circle>';
      if(i%Math.ceil(data.length/7)===0)svg+='<text x="'+x+'" y="241">'+data[i][0].slice(5,10)+'</text>';
    });
    $('#trend').innerHTML='<svg viewBox="0 0 710 254" aria-label="有效订单趋势">'+svg+'</svg>';
  }
  const split=JSON.parse($('#ring').dataset.values);
  let pos=0;
  const stops=split.map(([,n],i)=>{
    const color=['#365fee','#17bfaa','#ffb04a','#9b73fa'][i]||'hsl('+i*47+' 65% 60%)';
    all('.legend')[i].style.setProperty('--dot',color);
    const start=pos;
    pos+=100*n/split.reduce((sum,r)=>sum+r[1],0);
    return color+' '+start+'% '+pos+'%';
  });
  if(stops.length)$('#ring').style.background='conic-gradient('+stops.join(',')+')';
}
// Keep the existing Flask form format while editing rows individually.
all('textarea[name=channels], textarea[name=variants]').forEach(field=>{
  const box=document.createElement('section'), list=document.createElement('div');
  const channel=field.name==='channels', label=channel?'购买渠道':'商品款式';
  field.parentNode.before(box);
  field.parentNode.hidden=true;
  field.required=false;
  box.append(label,list);
  function update(){
    field.value=Array.from(list.children,row=>row.children[0].value.trim()+'|'+row.children[1].value).join('\n');
  }
  function add(line){
    const [name,value]=line.split('|'), row=document.createElement('div');
    row.className='config';
    row.innerHTML='<input required maxlength="100" pattern="[^|]+" placeholder="名称">'+(channel?
      '<select><option>第三方</option><option>自营</option></select>':
      '<input required type="number" min="0" max="99999999" step="0.01" placeholder="单价（元）">')+
      '<button type="button" class="secondary" aria-label="移除">×</button>';
    row.children[0].value=name;
    if(value)row.children[1].value=value;
    if(field.disabled){
      row.children[0].disabled=row.children[1].disabled=true;
      row.lastChild.remove();
    }else row.lastChild.onclick=()=>{if(list.children.length>1){row.remove();update();}};
    list.append(row);
  }
  field.value.split('\n').forEach(add);
  if(!field.disabled){
    const more=document.createElement('button');
    more.className='secondary';more.type='button';more.textContent='＋ 添加'+label;
    more.onclick=()=>{if(list.children.length<30)add('');};
    box.append(more);
    field.form.addEventListener('submit',update);
  }
});
