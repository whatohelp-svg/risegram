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
    if(res.status===400 && data.mode==='dropPreview') throw new Error(await res.text());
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
const sectionIcons = {
  users:'users', stats:'chart-column', grant:'wallet', localgifts:'gift', vermenu:'badge-check',
  nftmenu:'at-sign', ban:'hammer', risks:'shield-alert', riskclear:'shield-check', mkt:'store',
  buys:'receipt', recoverlist:'rotate-ccw', delphone:'trash-2', sup:'life-buoy', postmenu:'star',
  feat:'toggle-left', tasks:'list-checks', testers:'flask-conical', scam:'shield-alert',
  cast:'megaphone', logs:'scroll-text', legacy:'phone-forwarded', restorephone:'rotate-ccw',
  autojoin:'user-round-plus', maint:'wrench', admins:'shield', dbmenu:'database'
};
function navButton(item) {
  const b = button(item);
  const icon = document.createElementNS('http://www.w3.org/2000/svg','svg');
  const use = document.createElementNS(icon.namespaceURI,'use');
  use.setAttribute('href','/admin/nav-icons.svg#'+(sectionIcons[item.action.split(':')[1]] || 'layout-grid'));
  icon.setAttribute('aria-hidden','true');
  icon.append(use); b.prepend(icon);
  return b;
}
function giftImage(id) {
  return '/admin/gifts/'+encodeURIComponent(id)+'.webp';
}
function renderScreen() {
  const screen=state.screen, grid=el('giftGrid'), form=el('dropForm');
  grid.hidden=!screen.gifts;
  grid.replaceChildren(...(screen.gifts || []).map(gift=>{
    const card=make('button',''), img=document.createElement('img');
    img.alt=''; img.loading='lazy'; img.src=giftImage(gift.id);
    card.append(img,make('span',gift.title));
    card.onclick=()=>openPanel('action','adm:localgift:pick:'+gift.id,'Новый дроп');
    return card;
  }));
  form.hidden=!screen.editor;
  if(screen.editor) {
    if(form.dataset.gift!==screen.editor.id)form.reset();
    form.dataset.gift=screen.editor.id;
    el('giftTitle').textContent=screen.editor.title;
    el('giftImage').src=giftImage(screen.editor.id);
    el('upgradeField').hidden=!screen.editor.upgrade;
    form.elements.upgrade.disabled=!screen.editor.upgrade;
    scheduleField();
  } else delete form.dataset.gift;
  el('bodyText').textContent=screen.text;
  el('bodyText').hidden=!screen.text;
  el('controls').replaceChildren(...screen.buttons.filter(i=>!screen.gifts || !i.action.startsWith('adm:localgift:pick:')).map(button));
  el('inputForm').hidden=!state.input || Boolean(screen.editor) || screen.buttons.some(i=>i.action==='adm:localgift:publish');
}
function scheduleField(){
  const form=el('dropForm'), later=form.elements.when.value==='later';
  el('dateField').hidden=!later;
  form.elements.start.required=later;
}
el('dropForm').onchange=scheduleField;
el('dropForm').onsubmit=e=>{
  e.preventDefault();
  const f=e.target.elements;
  openPanel('dropPreview',{qty:Number(f.qty.value),price:Number(f.price.value),upgrade:f.upgrade.checked && !f.upgrade.disabled,
    when:f.when.value,start:f.start.value},'Подтверждение дропа');
};
function nav() {
  const query=el('search').value.toLocaleLowerCase('ru');
  const groups = new Map();
  for (const item of state.nav) {
    if (!item.label.toLocaleLowerCase('ru').includes(query)) continue;
    const section=item.action.split(':')[1];
    let group='Система';
    if (['users','stats','vermenu','nftmenu','testers'].includes(section)) group='Аккаунты';
    if (['grant','localgifts','mkt','buys','postmenu'].includes(section)) group='Экономика';
    if (['sup','ban','scam','risks','riskclear','delphone','recoverlist','restorephone'].includes(section)) group='Модерация';
    if (!groups.has(group)) groups.set(group,[]);
    groups.get(group).push(navButton(item));
  }
  const sections=[];
  for (const [name,items] of groups) {
    const section=make('section','');
    section.append(make('h2',name),...items);
    sections.push(section);
  }
  el('nav').replaceChildren(...sections);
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
    if(title)el('title').textContent=state.screen.gifts && !overview ? 'Подарки' : title;
    renderScreen();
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
    if(!el('app').hidden)try{const current=await post('console',{mode:'current'});state=current;renderScreen();}catch{}
  }finally{busy=false;}
}
const auth = el('auth');
const digits = [...auth.querySelectorAll('.otp-fields input')];
function distribute(index, text) {
  const code = text.replace(/\s/g,'');
  if (!code || !/^[a-f0-9]+$/i.test(code)) return false;
  if (code.length === 20) index = 0;
  if (code.length > (digits.length-index)*5) return false;
  let last = index;
  for (let offset=0; offset<code.length; offset+=5) {
    last=index+offset/5;
    digits[last].value=code.slice(offset,offset+5);
  }
  digits[Math.min(last+(digits[last].value.length===5 ? 1 : 0),3)].focus();
  return true;
}
digits.forEach((input,index)=>{
  input.addEventListener('input',()=>{
    el('loginError').textContent='';
    if(input.value.length>=5 && !distribute(index,input.value)) input.value=input.value.slice(0,5);
  });
  input.addEventListener('paste',event=>{
    const text=event.clipboardData.getData('text');
    if(text.trim().length>5 && distribute(index,text)) event.preventDefault();
  });
  input.addEventListener('keydown',event=>{
    if(event.key==='Backspace' && !input.value && index>0) {
      event.preventDefault(); digits[index-1].focus(); digits[index-1].select();
    }
  });
});
auth.onsubmit=async event=>{
  event.preventDefault();
  if(auth.dataset.stage)return;
  const code=digits.map(i=>i.value).join('');
  const motion=!matchMedia('(prefers-reduced-motion: reduce)').matches;
  const pause=ms=>new Promise(resolve=>setTimeout(resolve,motion?ms:0));
  el('loginError').textContent='';
  auth.dataset.stage='checking';
  digits.forEach(input=>input.disabled=true);
  el('authSubmit').disabled=true;
  el('authSubmit').textContent='Проверяем код…';
  try {
    await Promise.all([post('login',{code}),pause(650)]);
    auth.dataset.stage='verified';
    el('authTitle').textContent='Вход подтверждён';
    el('authSubmit').textContent='Открываем панель…';
    auth.reset();
    await pause(600);
    await openPanel('overview','','Обзор');
  } catch(err) {
    el('loginError').textContent=err.message;
  } finally {
    delete auth.dataset.stage;
    digits.forEach(input=>input.disabled=false);
    el('authTitle').textContent='Вход в панель';
    el('authSubmit').disabled=false;
    el('authSubmit').textContent='Подтвердить вход';
    if(!el('login').hidden){ digits[0].focus(); digits[0].select(); }
  }
};
el('inputForm').onsubmit=e=>{e.preventDefault();openPanel('input',e.target.elements.value.value);};
el('cmd').onsubmit=e=>{e.preventDefault();openPanel('command',e.target.elements.value.value,'Команды администратора');};
el('overviewNav').onclick=()=>openPanel('overview','','Обзор');
el('search').oninput=nav;
el('logout').onclick=async()=>{try{await post('console',{mode:'logout'});location.reload();}catch(e){el('notice').textContent=e.message;}};
post('console',{mode:'current'}).then(()=>openPanel('overview','','Обзор')).catch(()=>{});
