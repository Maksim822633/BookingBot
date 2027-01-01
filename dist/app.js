'use strict';
const SERVICES=[{id:'intro',name:'Вводное занятие',price:800},{id:'consult',name:'Консультация',price:1000},{id:'personal',name:'Персональная тренировка',price:1500}];
const HOURS=Array.from({length:10},(_,i)=>String(10+i).padStart(2,'0')+':00');
const KEY='bookingbot-demo-v1',statusNames={pending:'Ожидает',confirmed:'Подтверждена',cancelled:'Отменена',rejected:'Отклонена'};
const $=s=>document.querySelector(s),esc=s=>String(s??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
const mskNow=()=>new Date(Date.now()+3*3600000);
const today=()=>mskNow().toISOString().slice(0,10);
function shift(date,n){const dt=new Date(date+'T00:00:00Z');dt.setUTCDate(dt.getUTCDate()+n);return dt.toISOString().slice(0,10)}
const format=(date,opts)=>new Intl.DateTimeFormat('ru-RU',{timeZone:'UTC',...opts}).format(new Date(date+'T00:00:00Z'));
const labelDate=d=>format(d,{day:'numeric',month:'long'}),shortDate=d=>format(d,{day:'numeric',month:'short'});
const service=id=>SERVICES.find(s=>s.id===id);
const money=n=>new Intl.NumberFormat('ru-RU').format(n)+' ₽';
const clock=()=>mskNow().toISOString().slice(11,16);
const keySlot=(d,t)=>d+' '+t;
const closed=(d,t)=>d<today()||(d===today()&&t<=clock());
let storageFailed=false;
function seed(){const d=shift(today(),1);return {records:[{id:'BK-1001',service:'consult',date:d,time:'11:00',state:'confirmed',owner:'sample',reminded:false},{id:'BK-1002',service:'personal',date:d,time:'15:00',state:'pending',owner:'sample',reminded:false}],blocked:[keySlot(d,'18:00')],events:[{text:'Тестовая запись BK-1002 ожидает подтверждения',at:clock()}],seq:1002}}
function validStore(s){return s&&Array.isArray(s.records)&&s.records.every(r=>typeof r.id==='string'&&service(r.service)&&/^\d{4}-\d{2}-\d{2}$/.test(r.date)&&HOURS.includes(r.time)&&statusNames[r.state]&&['sample','self'].includes(r.owner))&&Array.isArray(s.blocked)&&Array.isArray(s.events)&&Number.isInteger(s.seq)}
function load(){try{const raw=localStorage.getItem(KEY);if(raw){const parsed=JSON.parse(raw);if(validStore(parsed))return parsed}}catch{storageFailed=true}return seed()}
let store=load(),adminDate=shift(today(),1),weekIndex=0,mode='client',phase='home',selection={},chat=[],toastTimer;
function save(){try{localStorage.setItem(KEY,JSON.stringify(store))}catch{storageFailed=true}}
save();
function event(text){store.events.unshift({text,at:clock()});store.events=store.events.slice(0,30)}
function active(r){return r.state==='pending'||r.state==='confirmed'}
function occupied(d,t){return store.records.find(r=>r.date===d&&r.time===t&&active(r))}
function slotState(d,t){const r=occupied(d,t);if(r)return r.state;if(closed(d,t))return 'past';return store.blocked.includes(keySlot(d,t))?'blocked':'free'}
function free(d,t){return slotState(d,t)==='free'}
function totalFree(d){return HOURS.filter(t=>free(d,t)).length}
function notify(text){const el=$('#toast');el.textContent=text;el.hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>el.hidden=true,3200)}
function msg(text,who='bot'){chat.push({text,who,at:clock()});chat=chat.slice(-55);renderChat()}
function renderChat(){const feed=$('#chat-feed');feed.replaceChildren();let tag=document.createElement('span');tag.className='day-tag';tag.textContent='Сегодня · '+labelDate(today());feed.append(tag);
 for(const m of chat){let el=document.createElement('div');el.className='message'+(m.who==='user'?' user':m.who==='notice'?' notice':'');if(m.who==='notice'){let b=document.createElement('b');b.textContent='BookingBot · уведомление';el.append(b)}el.append(document.createTextNode(m.text));let time=document.createElement('time');time.textContent=m.at;el.append(time);feed.append(el)}feed.scrollTop=feed.scrollHeight;}
function button(text,action,value='',opts={}){return `<button type="button" class="${opts.primary?'action-primary ':''}${opts.wide?'wide ':''}${opts.record?'record-btn':''}" data-action="${esc(action)}" data-value="${esc(value)}" ${opts.disabled?'disabled':''}>${esc(text)}${opts.sub?`<small>${esc(opts.sub)}</small>`:''}</button>`}
function renderProgress(){const steps=['service','date','time','confirm'],i=steps.indexOf(phase),el=$('#booking-progress');el.hidden=i<0;if(i<0){el.replaceChildren();return}el.innerHTML=['Услуга','Дата','Время','Заявка'].map((name,n)=>`<div class="${n<i?'done':n===i?'current':''}" ${n===i?'aria-current="step"':''}><i></i>${name}</div>`).join('')}
function showActions(title,body,cols='one'){renderProgress();$('#chat-actions').innerHTML=`<p class="action-title">${esc(title)}</p><div class="chat-grid ${cols}">${body}</div>`;$('#chat-feed').scrollTop=$('#chat-feed').scrollHeight;$('#chat-actions').scrollTop=0}
function home(announce=false){phase='home';selection={};if(announce)msg('Чем могу помочь? Запишитесь на занятие или посмотрите свои записи.');showActions('Выберите действие',button('Записаться','book','',{primary:true})+button('Мои записи','my')+button('Услуги и цены','prices')+(store.records.some(r=>r.owner==='self'&&r.state==='pending')?button('Перейти в админ-панель','admin'):''))}
function start(){chat=[];msg('Привет! Я BookingBot 🌿\nПомогу выбрать занятие и свободное время. Запись занимает несколько шагов.');home()}
function showServices(){phase='service';showActions('Выберите услугу',SERVICES.map(s=>button(s.name,'service',s.id,{sub:'60 мин · '+money(s.price)})).join('')+button('Главное меню','home'))}
function chooseDates(n=0){phase='date';selection.week=n;selection.time=null;const base=shift(today(),n*7);showActions('Выберите дату (МСК)',Array.from({length:7},(_,i)=>shift(base,i)).map(d=>button(shortDate(d),'date',d,{sub:totalFree(d)+' свободно',disabled:!totalFree(d)})).join('')+button(n?'Предыдущие 7 дней':'Следующие 7 дней','dates',n?0:1,{wide:true})+(selection.moveId?button('Оставить прежнюю запись','my','',{wide:true}):button('Назад к услугам','book','',{wide:true})),'')}
function chooseTimes(){phase='time';const d=selection.date;showActions('Свободное время · '+labelDate(d),HOURS.map(t=>button(t,'time',t,{disabled:!free(d,t),sub:slotState(d,t)==='free'?'':slotState(d,t)==='past'?'прошло':'занято'})).join('')+button('Выбрать другой день','dates',Math.min(1,Math.max(0,Math.floor((new Date(d)-new Date(today()))/604800000))),{wide:true})+(selection.moveId?button('Оставить прежнюю запись','my','',{wide:true}):button('Главное меню','home','',{wide:true})),'')}
function confirmPage(){phase='confirm';const s=service(selection.service),r=store.records.find(x=>x.id===selection.moveId);
 if(selection.moveId){
   if(!r||!active(r)||r.owner!=='self'||closed(r.date,r.time)){msg('Эта запись уже недоступна для переноса.');myRecords();return}
   msg('Перенос '+r.id+'\nБыло: '+labelDate(r.date)+', '+r.time+'\nСтанет: '+labelDate(selection.date)+', '+selection.time+' МСК.\nНовое время потребует подтверждения.');
   showActions('Подтвердите перенос',button('Подтвердить перенос','confirm','',{primary:true})+button('Изменить время','backtime')+button('Оставить прежнюю запись','my'));return
 }
 msg('Проверьте запись:\n'+s.name+' · '+money(s.price)+'\n'+labelDate(selection.date)+', '+selection.time+' МСК\nПродолжительность — 60 мин.');showActions('Подтвердите заявку',button('Отправить заявку','confirm','',{primary:true})+button('Изменить время','backtime')+button('Отмена','home'))}
function myRecords(){phase='my';selection={};const list=store.records.filter(r=>r.owner==='self').slice().reverse();if(!list.length){msg('У вас пока нет записей.');home();return}
 msg('Ваши записи: '+list.filter(r=>active(r)&&!closed(r.date,r.time)).length+' активных.');
 const cards=list.map(r=>`<article class="ticket"><div class="ticket-top"><span class="ticket-id">${esc(r.id)}</span><span class="status ${r.state}">${esc(r.movedTo?'Перенесена':statusNames[r.state])}</span></div><b>${esc(service(r.service).name)}</b><div class="ticket-time">${esc(labelDate(r.date))} · ${esc(r.time)} МСК</div><small>${esc(money(service(r.service).price))} · 60 мин${r.movedFrom?' · вместо '+esc(r.movedFrom):''}${r.movedTo?' · → '+esc(r.movedTo):''}</small>${active(r)&&!closed(r.date,r.time)?`<div class="ticket-actions">${button('Перенести','move',r.id)}${button('Отменить','cancelask',r.id)}</div>`:''}</article>`).join('');
 showActions('Мои записи',cards+button('Новая запись','book','',{primary:true})+button('Главное меню','home'))}
function refreshChatActions(){if(phase==='time'&&selection.date)chooseTimes();else if(phase==='date'){chooseDates(selection.week||0)}else if(phase==='my'){const old=chat.slice();myRecords();chat=old;renderChat()}}
function changeRecord(id,newState,source){const r=store.records.find(x=>x.id===id);if(!r||!active(r)||closed(r.date,r.time))return false;if(newState==='confirmed'&&r.state!=='pending')return false;if(newState==='rejected'&&r.state!=='pending')return false;if(source==='client'&&r.owner!=='self')return false;r.state=newState;event(r.id+': '+statusNames[newState].toLowerCase());save();renderAdmin();refreshChatActions();if(phase==='home')home();if(r.owner==='self'){if(source==='admin')msg(r.id+' · '+statusNames[newState]+'.\n'+service(r.service).name+' · '+labelDate(r.date)+' '+r.time,'notice')}notify(r.id+': '+statusNames[newState]);return true}
$('#chat-actions').addEventListener('click',e=>{const b=e.target.closest('button[data-action]');if(!b||b.disabled)return;let a=b.dataset.action,v=b.dataset.value;
 if(a==='home'){home(true);return}
 if(a==='admin'){selectMode('admin');$('#admin-pane').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'start'});return}
 if(a==='book'){msg('Записаться','user');msg('Выберите подходящую услугу. Все занятия занимают один час.');selection={};showServices();return}
 if(a==='prices'){msg('Услуги и цены','user');msg(SERVICES.map(s=>s.name+' — '+money(s.price)+' / 60 мин').join('\n'));home();return}
 if(a==='service'){if(!service(v))return;selection.service=v;msg(service(v).name,'user');msg('Отлично! Выберите дату.');chooseDates(0);return}
 if(a==='move'){const r=store.records.find(x=>x.id===v&&x.owner==='self'&&active(x)&&!closed(x.date,x.time));if(!r){msg('Запись недоступна для переноса.');myRecords();return}selection={service:r.service,moveId:r.id};msg('Перенести '+r.id,'user');msg('Выберите новую дату. Пока не подтвердите перенос, прежняя запись сохранится.');chooseDates(0);return}
 if(a==='dates'){chooseDates(Number(v)||0);return}
 if(a==='date'){if(!selection.service||!/^\d{4}-\d{2}-\d{2}$/.test(v)||v<today()||v>shift(today(),13))return;selection.date=v;msg(labelDate(v),'user');chooseTimes();return}
 if(a==='time'){if(!selection.service||!selection.date||!HOURS.includes(v)||!free(selection.date,v)){msg('Это время уже недоступно. Выберите другое.');chooseTimes();return}selection.time=v;msg(v,'user');confirmPage();return}
 if(a==='backtime'){chooseTimes();return}
 if(a==='confirm'){
   if(phase!=='confirm'||!service(selection.service)||!selection.date||!HOURS.includes(selection.time))return;
   const fresh=load();if(validStore(fresh)&&!storageFailed)store=fresh;
   if(!free(selection.date,selection.time)){msg('Слот уже недоступен. Выберите другое время.');chooseTimes();renderAdmin();return}
   const previous=selection.moveId&&store.records.find(x=>x.id===selection.moveId);
   if(selection.moveId&&(!previous||previous.owner!=='self'||!active(previous)||closed(previous.date,previous.time)||previous.service!==selection.service)){msg('Исходная запись уже недоступна.');renderAdmin();myRecords();return}
   const r={id:'BK-'+(++store.seq),service:selection.service,date:selection.date,time:selection.time,state:'pending',owner:'self',reminded:false};if(previous){previous.state='cancelled';previous.movedTo=r.id;r.movedFrom=previous.id;event('Перенос '+previous.id+' → '+r.id)}else event('Новая заявка '+r.id+' · '+service(r.service).name);store.records.push(r);save();
   msg(previous?'Подтвердить перенос':'Отправить заявку','user');msg((previous?'Запись перенесена: '+previous.id+' → '+r.id+'. Старая запись отменена.':'Заявка '+r.id+' принята!')+'\n'+labelDate(r.date)+', '+r.time+' МСК.\nОжидайте подтверждения администратора.');
   adminDate=r.date;weekIndex=r.date>=shift(today(),7)?1:0;$('#status-filter').value='all';$('#week-records').checked=false;$('#record-search').value='';renderAdmin();home();return
 }
 if(a==='my'){msg('Мои записи','user');myRecords();return}
 if(a==='cancelask'){const r=store.records.find(x=>x.id===v&&x.owner==='self'&&active(x));if(!r)return;phase='cancel';msg('Отменить '+r.id+'?');showActions('Подтвердите отмену',button('Да, отменить','cancel',r.id,{primary:true})+button('Оставить запись','my'));return}
 if(a==='cancel'){if(changeRecord(v,'cancelled','client'))msg('Запись '+v+' отменена. Слот снова доступен.');else msg('Запись уже недоступна для отмены.');home()}
});
$('#chat-form').addEventListener('submit',e=>{e.preventDefault();const input=$('#chat-input'),v=input.value.trim().toLowerCase();input.value='';if(!v)return;if(v==='/start'||v==='начать'){start();return}if(v==='/my'||v==='мои записи'){msg('Мои записи','user');myRecords();return}if(v==='/book'||v==='записаться'){msg('Записаться','user');selection={};showServices();return}msg('Доступные команды: /start, /book, /my. Можно также воспользоваться кнопками.');});
$('#restart-chat').addEventListener('click',start);
function renderWeek(base){
 const days=Array.from({length:7},(_,i)=>shift(base,i)),tot={confirmed:0,pending:0,revenue:0,capacity:0};
 const datasets=days.map(d=>{const relevant=store.records.filter(r=>r.date===d&&active(r)&&!closed(d,r.time)),confirmed=relevant.filter(r=>r.state==='confirmed').length,pending=relevant.length-confirmed,capacity=HOURS.filter(t=>!closed(d,t)&&slotState(d,t)!=='blocked').length;tot.confirmed+=confirmed;tot.pending+=pending;tot.capacity+=capacity;tot.revenue+=relevant.filter(r=>r.state==='confirmed').reduce((n,r)=>n+service(r.service).price,0);return {d,confirmed,pending,capacity}});
 $('#week-range').textContent=shortDate(days[0])+' — '+shortDate(days[6]);
 $('#week-revenue').textContent=money(tot.revenue);$('#week-fill').textContent=(tot.confirmed+tot.pending)+' / '+tot.capacity+' будущих слотов занято';
 $('#week-chart').innerHTML=datasets.map(({d,confirmed,pending,capacity})=>`<button type="button" class="week-bar" data-chart-date="${d}" aria-pressed="${d===adminDate}" aria-label="${esc(labelDate(d))}: ${confirmed} подтверждено, ${pending} ожидает"><span class="bar-track"><i class="confirmed" style="height:${capacity?confirmed/capacity*100:0}%"></i><i class="pending" style="height:${capacity?pending/capacity*100:0}%"></i></span><span>${esc(format(d,{weekday:'short'}))}</span></button>`).join('');
 $('#mini-confirmed').textContent=tot.confirmed;$('#mini-pending').textContent=tot.pending;
 $('#mini-chart').innerHTML=datasets.map(({confirmed,pending,capacity})=>`<i style="--v:${capacity?(confirmed+pending)/capacity*100:0}%"></i>`).join('');
}
function renderAdmin(){
 $('#stat-pending').textContent=store.records.filter(r=>r.state==='pending'&&!closed(r.date,r.time)).length;
 $('#pending-badge').textContent=$('#stat-pending').textContent;
 $('#stat-confirmed').textContent=store.records.filter(r=>r.state==='confirmed'&&!closed(r.date,r.time)).length;
 $('#stat-free').textContent=totalFree(adminDate);
 const base=shift(today(),weekIndex*7);$('#month-label').textContent=format(base,{month:'long',year:'numeric'});$('#prev-week').disabled=weekIndex===0;$('#next-week').disabled=weekIndex===1;renderWeek(base);
 $('#calendar').innerHTML=Array.from({length:7},(_,i)=>{const d=shift(base,i),n=store.records.filter(r=>r.date===d&&active(r)).length;return `<button class="cal-day" type="button" data-date="${d}" aria-label="${esc(labelDate(d))}" aria-pressed="${d===adminDate}"><span>${esc(format(d,{weekday:'short'}))}</span><b>${Number(d.slice(8))}</b><small>${n?'зап. '+n:'—'}</small></button>`}).join('');
 $('#admin-slots').innerHTML=HOURS.map(t=>{const st=slotState(adminDate,t),text={free:'свободно',pending:'ожидает',confirmed:'запись',blocked:'закрыто',past:'прошло'}[st];return `<button class="admin-slot" data-time="${t}" data-state="${st}" ${['pending','confirmed','past'].includes(st)?'disabled':''} type="button" aria-label="${t} — ${text}">${t}<small>${text}</small></button>`}).join('');
 $('#selected-date').textContent=labelDate(adminDate);
 const filter=$('#status-filter').value,search=$('#record-search').value.trim().toLowerCase(),wholeWeek=$('#week-records').checked,records=store.records.filter(r=>(wholeWeek?(r.date>=base&&r.date<=shift(base,6)):r.date===adminDate)&&(filter==='all'||r.state===filter||(filter==='cancelled'&&r.state==='rejected'))&&(!search||(r.id+' '+service(r.service).name+' '+r.time).toLowerCase().includes(search))).sort((a,b)=>a.date.localeCompare(b.date)||a.time.localeCompare(b.time)||a.id.localeCompare(b.id));$('#record-count').textContent=records.length;
 $('#records').innerHTML=records.length?records.map(r=>{let actions='';if(active(r)&&!closed(r.date,r.time)){if(r.state==='pending')actions=`<button class="confirm" data-record="${esc(r.id)}" data-op="confirmed">Подтвердить</button><button class="danger" data-record="${esc(r.id)}" data-op="rejected">Отклонить</button>`;else actions=`<button data-record="${esc(r.id)}" data-op="reminder" ${r.reminded?'disabled':''}>${r.reminded?'Напоминание показано':'Тест напоминания'}</button><button class="danger" data-record="${esc(r.id)}" data-op="cancelled">Отменить</button>`;}return `<article class="record"><div class="record-top"><div><div class="record-service">${esc(service(r.service).name)}</div><p class="record-info">${esc(r.id)} · ${wholeWeek?esc(shortDate(r.date))+' · ':''}${esc(r.time)} · ${r.owner==='self'?'Вы (демо)':'Тестовый клиент'}${r.movedFrom?' · перенос '+esc(r.movedFrom):''}${r.movedTo?' · → '+esc(r.movedTo):''}</p></div><span class="status ${r.state}">${esc(r.movedTo?'Перенесена':statusNames[r.state])}</span></div>${actions?`<div class="record-actions">${actions}</div>`:''}</article>`}).join(''):'<p class="empty">Нет записей по выбранным условиям.</p>';
 $('#notifications').innerHTML=store.events.length?store.events.slice(0,7).map(e=>`<div class="event">${esc(e.text)}<span>${esc(e.at)} · локальное событие</span></div>`).join(''):'<p class="empty">Новых уведомлений нет.</p>'
}
$('#calendar').addEventListener('click',e=>{const b=e.target.closest('[data-date]');if(b){adminDate=b.dataset.date;renderAdmin()}});
for(const [id,delta] of [['#prev-week',-1],['#next-week',1]])$(id).addEventListener('click',()=>{weekIndex=Math.min(1,Math.max(0,weekIndex+delta));adminDate=shift(today(),weekIndex*7);renderAdmin()});
$('#admin-slots').addEventListener('click',e=>{const b=e.target.closest('[data-time]');if(!b||b.disabled)return;const t=b.dataset.time,k=keySlot(adminDate,t);if(slotState(adminDate,t)==='blocked'&&!closed(adminDate,t)){store.blocked=store.blocked.filter(x=>x!==k);event('Открыт слот '+shortDate(adminDate)+' '+t);notify('Слот открыт.')}else if(free(adminDate,t)){store.blocked.push(k);event('Закрыт слот '+shortDate(adminDate)+' '+t);notify('Слот закрыт для записи.')}save();renderAdmin();refreshChatActions()});
$('#status-filter').addEventListener('change',renderAdmin);$('#record-search').addEventListener('input',renderAdmin);$('#week-records').addEventListener('change',renderAdmin);$('#week-chart').addEventListener('click',e=>{const b=e.target.closest('[data-chart-date]');if(b){adminDate=b.dataset.chartDate;renderAdmin()}});
$('#records').addEventListener('click',e=>{const b=e.target.closest('[data-record]');if(!b||b.disabled)return;const r=store.records.find(x=>x.id===b.dataset.record);if(!r)return;let op=b.dataset.op;if(op==='reminder'){
 if(r.state!=='confirmed'||r.reminded||closed(r.date,r.time))return;r.reminded=true;event('Тест напоминания '+r.id);save();if(r.owner==='self')msg('Напоминание (тест): '+service(r.service).name+'\n'+labelDate(r.date)+', '+r.time+' МСК. Ждём вас!','notice');renderAdmin();notify('Тестовое напоминание добавлено.');return
 }changeRecord(r.id,op,'admin');
});
$('#download').addEventListener('click',()=>{let rows=[['ID','Услуга','Дата','Время МСК','Статус','Клиент','Перенос'],...store.records.map(r=>[r.id,service(r.service).name,r.date,r.time,r.movedTo?'Перенесена':statusNames[r.state],r.owner==='self'?'Демо-клиент':'Тестовый клиент',r.movedTo?'В '+r.movedTo:r.movedFrom?'Из '+r.movedFrom:''])];const output=rows.map(row=>row.map(v=>'"'+String(v).replace(/"/g,'""')+'"').join(';')).join('\r\n'),url=URL.createObjectURL(new Blob(['\ufeff'+output],{type:'text/csv;charset=utf-8'})),a=document.createElement('a');a.href=url;a.download='BookingBot-records.csv';document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),2000);notify('CSV сформирован.')});
function selectMode(newMode){mode=newMode;$('.demo-grid').dataset.mode=mode;for(const b of document.querySelectorAll('.mode')){const a=b.dataset.mode===mode;b.classList.toggle('active',a);b.setAttribute('aria-pressed',a)}}
document.querySelectorAll('[data-demo-mode]').forEach(a=>a.addEventListener('click',()=>selectMode(a.dataset.demoMode)));
$('.mode-switch').addEventListener('click',e=>{const b=e.target.closest('[data-mode]');if(b)selectMode(b.dataset.mode)});
$('#reset').addEventListener('click',()=>$('#reset-dialog').showModal());$('#reset-no').addEventListener('click',()=>$('#reset-dialog').close());$('#reset-yes').addEventListener('click',()=>{store=seed();save();adminDate=shift(today(),1);weekIndex=0;$('#status-filter').value='all';$('#record-search').value='';$('#week-records').checked=false;selectMode('client');renderAdmin();start();$('#reset-dialog').close();notify('Демо сброшено.')});
window.addEventListener('storage',e=>{if(e.key===KEY){store=load();renderAdmin();refreshChatActions()}});
selectMode('client');start();renderAdmin();
if(storageFailed)notify('Локальное сохранение недоступно; демо работает до перезагрузки.');
