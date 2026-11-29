'use strict';
const el = id => document.getElementById(id);
const make = (tag, text) => Object.assign(document.createElement(tag), {textContent:text});
const number = n => Number(n || 0).toLocaleString('ru-RU');
let state, selected = '', busy = false;
async function post(url, data) {
  const res = await fetch('/admin/' + url, {method:'POST', headers:{'Content-Type':'application/json','X-RiseGram-Admin':'1'},body:JSON.stringify(data)});
  if (!res.ok) {
    if ([401,403].includes(res.status) && url==='console') {el('app').hidden=true;el('login').hidden=false;}
    const msg = {401:'Запросите новый код командой /webadmin.',403:'Доступ запрещён.',409:'Экран изменился. Откройте раздел заново.'};
    throw new Error(msg[res.status] || 'Не удалось получить ответ. Перед повтором проверьте состояние операции.');
  }
  return res.json();
}
function label(text) {
  return text.replace(/^[\p{Extended_Pictographic}\uFE0F\u200D\s]+/u,'').trim() || text;
}
function button(item) {
  const b = make('button',label(item.label));
  b.onclick=()=>openPanel('action',item.action,label(item.label));
  if(item.action===selected)b.className='active';
  return b;
}
function nav() {
  const query=el('search').value.toLocaleLowerCase('ru');
  el('nav').replaceChildren(...state.nav.filter(i=>i.label.toLocaleLowerCase('ru').includes(query)).map(button));
}
function summary(data) {
  const s=data.stats;
  el('metrics').replaceChildren(...[['Игроки',s.users],['Новые за сутки',s.new_day],['Покупки',s.purchases],['Продажи на маркете',s.market_sold]].map(([label,val])=>{
    const card=make('article',label);card.append(make('b',number(val)));return card;
  }));
  const max=Math.max(1,...data.days.map(([,n])=>n));
  el('bars').replaceChildren(...data.days.map(([day,n])=>{
    const col=make('div','');col.append(make('small',number(n)));
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg'),rect=document.createElementNS(svg.namespaceURI,'rect');
    svg.setAttribute('viewBox','0 0 40 100');svg.setAttribute('preserveAspectRatio','none');
    const height=100*n/max;rect.setAttribute('y',100-height);rect.setAttribute('height',height);rect.setAttribute('width',40);rect.setAttribute('rx',3);svg.append(rect);
    col.append(svg,make('small',day.slice(8)+'.'+day.slice(5,7)));return col;
  }));
  const total=s.market_active+s.market_sold;
  el('arc').setAttribute('stroke-dasharray',String(total?100*s.market_sold/total:0)+' 100');
  el('marketTotal').textContent=number(total);el('legend').textContent='Продано '+number(s.market_sold)+' · В продаже '+number(s.market_active);
}
async function openPanel(mode,value,title) {
  if(busy)return;
  busy=true;el('notice').textContent='';
  try{
    state=await post('console',{mode,value,revision:state?.revision});
    const overview=mode==='overview';
    if(overview){selected='';summary(state);}
    else if(mode==='action')selected=value;
    el('login').hidden=true;el('app').hidden=false;
    nav();el('overview').hidden=!overview;el('operation').hidden=overview;
    if(title)el('title').textContent=title;
    el('bodyText').textContent=state.screen.text;
    el('controls').replaceChildren(...state.screen.buttons.map(button));
    el('inputForm').hidden=!state.input;
    el('notice').textContent=state.notice||'';
    el('inputForm').reset();
    if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      const surface = el(overview ? 'overview' : 'operation');
      surface.animate([
        { opacity: 0, transform: 'translateY(9px)' },
        { opacity: 1, transform: 'translateY(0)' }
      ], { duration: 320, easing: 'cubic-bezier(.2,.8,.2,1)' });
    }
  }catch(e){
    el(el('app').hidden?'loginError':'notice').textContent=e.message;
    if(!el('app').hidden)try{const current=await post('console',{mode:'current'});state=current;el('controls').replaceChildren(...state.screen.buttons.map(button));el('inputForm').hidden=!state.input;el('bodyText').textContent=state.screen.text;}catch{}
  }finally{busy=false;}
}
el('auth').onsubmit=async e=>{e.preventDefault();try{await post('login',{code:e.target.code.value});e.target.reset();await openPanel('overview','','Обзор');}catch(err){el('loginError').textContent=err.message;}};
el('inputForm').onsubmit=e=>{e.preventDefault();openPanel('input',e.target.elements.value.value);};
el('cmd').onsubmit=e=>{e.preventDefault();openPanel('command',e.target.elements.value.value,'Команды администратора');};
el('overviewNav').onclick=()=>openPanel('overview','','Обзор');
el('search').oninput=nav;
el('logout').onclick=async()=>{try{await post('console',{mode:'logout'});location.reload();}catch(e){el('notice').textContent=e.message;}};
post('console',{mode:'current'}).then(()=>openPanel('overview','','Обзор')).catch(()=>{});
