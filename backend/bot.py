"""Optional Telegram Bot API long-polling adapter.
Run only with your own BotFather token and administrator Telegram numeric ID.
No API requests are made on import. The browser demo is standalone.
"""
from __future__ import annotations
from datetime import timedelta
import json
import os
import re
import sys
import time
import urllib.request
import urllib.error
from core import DB, BookingError, SERVICES, HOURS, summary, now_msk, validate_slot

class APIError(Exception):
    def __init__(self,code=0,retry_after=None):
        super().__init__('Telegram API request failed.')
        self.code=code;self.retry_after=retry_after

class Telegram:
    def __init__(self,token):
        if not re.fullmatch(r'\d+:[A-Za-z0-9_-]{20,}',token):
            raise ValueError('Укажите корректный BOT_TOKEN.')
        self.base='https://api.telegram.org/bot'+token+'/'
    def call(self,method,**payload):
        req=urllib.request.Request(self.base+method, data=json.dumps(payload,ensure_ascii=False).encode(),headers={'Content-Type':'application/json'},method='POST')
        try:
            with urllib.request.urlopen(req,timeout=int(payload.get('timeout',0))+15) as result:
                data=json.load(result)
        except urllib.error.HTTPError as e:
            try: data=json.load(e)
            except Exception: data={}
            raise APIError(int(data.get('error_code',e.code)),data.get('parameters',{}).get('retry_after')) from None
        except (OSError,ValueError):
            raise APIError() from None
        if not data.get('ok'):
            raise APIError(int(data.get('error_code',0)),data.get('parameters',{}).get('retry_after'))
        return data.get('result')
    def send(self,chat,text,rows=None):
        p={'chat_id':chat,'text':text}
        if rows:p['reply_markup']={'inline_keyboard':rows}
        return self.call('sendMessage',**p)
    def answer(self,id,text=None):
        p={'callback_query_id':id}
        if text:p['text']=text
        return self.call('answerCallbackQuery',**p)

def btn(text,data):return {'text':text,'callback_data':data}
def rows(items,n=2):return [items[i:i+n] for i in range(0,len(items),n)]

class Bot:
    def __init__(self,db,api):self.db=db;self.api=api
    def home(self,chat):
        menu=[[btn('Записаться','book')],[btn('Мои записи','my')],[btn('Услуги и цены','prices')]]
        if chat==self.db.admin_id:menu.append([btn('Администратор','admin')])
        self.api.send(chat,'Привет! Я BookingBot 🌿\nВыберите услугу, дату и удобное время.',menu)
    def book(self,chat):
        self.api.send(chat,'Выберите услугу · 60 минут:',[[btn(f'{name} · {cost} ₽',f's:{sid}')] for sid,(name,cost) in SERVICES.items()]+[[btn('Меню','home')]])
    def dates(self,chat,sid,week=0):
        if sid not in SERVICES or week not in (0,1):raise BookingError('Неизвестная услуга.')
        now=self.db.clock().date();items=[]
        for i in range(week*7,week*7+7):
            day=(now+timedelta(days=i)).isoformat();n=len(self.db.slots(day))
            if n:items.append(btn(f'{day[8:10]}.{day[5:7]} ({n})',f'd:{sid}:{day}'))
        self.api.send(chat,'Выберите дату (МСК):',rows(items,3)+[[btn('Другая неделя',f'w:{sid}:{1-week}')],[btn('Назад','book')]])
    def times(self,chat,sid,day):
        if sid not in SERVICES:raise BookingError('Неизвестная услуга.')
        available=self.db.slots(day)
        self.api.send(chat,'Свободное время '+day+' (МСК):' if available else 'Свободного времени на эту дату нет.',rows([btn(h,f't:{sid}:{day}:{h.replace(":","")}') for h in available],3)+[[btn('Другая дата',f's:{sid}')],[btn('Меню','home')]])
    def preview(self,chat,sid,day,hhmm):
        if sid not in SERVICES or not re.fullmatch(r'\d{4}',hhmm):raise BookingError('Некорректная услуга или время.')
        hour=hhmm[:2]+':'+hhmm[2:]
        validate_slot(day,hour,self.db.clock())
        if hour not in self.db.slots(day):raise BookingError('Слот недоступен. Выберите другой.')
        name,cost=SERVICES[sid]
        self.api.send(chat,f'Проверьте запись:\n{name} · {cost} ₽\n{day}, {hour} МСК · 60 мин',[[btn('Отправить заявку',f'c:{sid}:{day}:{hhmm}')],[btn('Изменить время',f'd:{sid}:{day}'),btn('Отмена','home')]])
    def my(self,chat):
        records=self.db.my_bookings(chat)
        if not records:self.api.send(chat,'У вас пока нет записей.',[[btn('Записаться','book')]]);return
        for r in records[:10]:
            actions=[]
            if r['status'] in ('pending','confirmed'):
                try:validate_slot(r['day'],r['hour'],self.db.clock())
                except BookingError: pass
                else:actions=[[btn('Перенести',f'mw:{r["id"]}:0'),btn('Отменить',f'xq:{r["id"]}')]]
            self.api.send(chat,summary(r),actions)
        self.api.send(chat,'Выберите действие.',[[btn('Новая запись','book'),btn('Меню','home')]])
    def move_dates(self,chat,booking_id,week):
        old=self.db.movable(chat,booking_id)
        now=self.db.clock().date();items=[]
        for i in range(week*7,week*7+7):
            day=(now+timedelta(days=i)).isoformat()
            count=len(self.db.slots(day))
            if count:items.append(btn(f"{day[8:10]}.{day[5:7]} ({count})",f"md:{booking_id}:{day}"))
        self.api.send(chat,f"Перенос BK-{old['id']:04d}: выберите новую дату. Старая запись сохранится до подтверждения переноса.",rows(items,3)+[[btn('Другая неделя',f'mw:{booking_id}:{1-week}')],[btn('Отмена','my')]])
    def move_times(self,chat,booking_id,day):
        self.db.movable(chat,booking_id)
        available=self.db.slots(day)
        self.api.send(chat,'Выберите новое время '+day+' (МСК):',rows([btn(h,f'mt:{booking_id}:{day}:{h.replace(":","")}') for h in available],3)+[[btn('Другая дата',f'mw:{booking_id}:0')],[btn('Отмена','my')]])
    def move_preview(self,chat,booking_id,day,hhmm):
        old=self.db.movable(chat,booking_id)
        hour=hhmm[:2]+':'+hhmm[2:]
        validate_slot(day,hour,self.db.clock())
        if hour not in self.db.slots(day):raise BookingError('Слот недоступен. Исходная запись сохранена.')
        self.api.send(chat,f"Перенести BK-{booking_id:04d}?\nБыло: {old['day']} {old['hour']}\nСтанет: {day} {hour} МСК\nНовое время потребует подтверждения.",[[btn('Подтвердить перенос',f'mc:{booking_id}:{day}:{hhmm}')],[btn('Изменить время',f'md:{booking_id}:{day}'),btn('Отмена','my')]])
    def admin_page(self,chat):
        self.db.admin(chat);today=self.db.clock().date()
        self.api.send(chat,'Панель администратора\nВыберите дату.\n/day ГГГГ-ММ-ДД — записи\n/block ГГГГ-ММ-ДД ЧЧ:ММ — закрыть слот\n/unblock — открыть слот',rows([btn((today+timedelta(days=i)).isoformat(),f'a:{(today+timedelta(days=i)).isoformat()}') for i in range(14)],2)+[[btn('Отчёт за неделю','aw:0')]])
    def admin_week(self,chat,week=0):
        data=self.db.week_report(chat,week)
        total={k:sum(r[k] for r in data) for k in ('capacity','confirmed','pending','revenue')}
        lines=[f"Отчёт {data[0]['day']} — {data[-1]['day']}",f"Подтверждённые записи: {total['confirmed']}",f"Ожидают: {total['pending']}",f"Занято: {total['confirmed']+total['pending']} / {total['capacity']} будущих слотов",f"Стоимость подтверждённых записей: {total['revenue']} ₽",""]
        for d in data:
            lines.append(f"{d['day'][8:10]}.{d['day'][5:7]}: {d['confirmed']} подтверждено, {d['pending']} ожидают.")
        self.api.send(chat,'\n'.join(lines),[[btn('Другая неделя',f'aw:{1-week}')],[btn('Календарь','admin')]])
    def admin_day(self,chat,day):
        records=self.db.day_bookings(chat,day)
        self.api.send(chat,'Расписание '+day+'\nСвободно: '+(', '.join(self.db.slots(day)) or 'нет')+'\nЗаписей: '+str(len(records)))
        for r in records:
            options=[]
            if r['status'] in ('pending','confirmed'):
                try:validate_slot(r['day'],r['hour'],self.db.clock())
                except BookingError:pass
                else:
                    if r['status']=='pending':options=[[btn('Подтвердить',f'ac:{r["id"]}'),btn('Отклонить',f'ar:{r["id"]}')]]
                    else:options=[[btn('Отменить',f'ax:{r["id"]}')]]
            self.api.send(chat,summary(r),options)
        self.api.send(chat,'Действия',[[btn('Календарь','admin')]])
    def on_message(self,m):
        chat=m.get('chat',{});actor=m.get('from',{}).get('id')
        if chat.get('type')!='private' or actor!=chat.get('id'):return
        text=m.get('text','').strip();parts=text.split()
        command=(parts[0].split('@')[0] if parts else '').lower()
        if command=='/start':self.home(actor)
        elif command=='/book':self.book(actor)
        elif command=='/my':self.my(actor)
        elif command=='/admin':self.admin_page(actor)
        elif command=='/week':self.admin_week(actor)
        elif command=='/day':
            if len(parts)!=2:raise BookingError('Формат: /day ГГГГ-ММ-ДД')
            self.admin_day(actor,parts[1])
        elif command in ('/block','/unblock'):
            if len(parts)!=3:raise BookingError('Формат: /block ГГГГ-ММ-ДД ЧЧ:ММ')
            self.db.block(actor,parts[1],parts[2],command=='/block')
            self.api.send(actor,'Слот закрыт.' if command=='/block' else 'Слот открыт.')
        else:self.home(actor)
    def on_callback(self,q):
        actor=q.get('from',{}).get('id');m=q.get('message') or {};chat=m.get('chat',{})
        if not actor or actor!=chat.get('id') or chat.get('type')!='private':self.api.answer(q['id'],'Личный чат с ботом.');return
        self.api.answer(q['id'])
        parts=q.get('data','').split(':');op=parts[0]
        if op=='home':self.home(actor)
        elif op=='book':self.book(actor)
        elif op=='my':self.my(actor)
        elif op=='prices':self.api.send(actor,'\n'.join(f'{name} — {cost} ₽ / 60 мин' for name,cost in SERVICES.values()),[[btn('Записаться','book')]])
        elif op=='s' and len(parts)==2:self.dates(actor,parts[1])
        elif op=='w' and len(parts)==3 and parts[2] in ('0','1'):self.dates(actor,parts[1],int(parts[2]))
        elif op=='d' and len(parts)==3:self.times(actor,*parts[1:])
        elif op=='t' and len(parts)==4:self.preview(actor,*parts[1:])
        elif op=='c' and len(parts)==4 and re.fullmatch(r'\d{4}',parts[3]):
            r,created=self.db.create(actor,parts[1],parts[2],parts[3][:2]+':'+parts[3][2:],f'{actor}:{m.get("message_id")}:{q.get("data")}')
            self.api.send(actor,('Заявка отправлена! Ожидайте подтверждения.\n' if created else 'Эта заявка уже существует.\n')+summary(r),[[btn('Мои записи','my'),btn('Меню','home')]])
        elif op=='mw' and len(parts)==3 and parts[1].isdigit() and parts[2] in ('0','1'):self.move_dates(actor,int(parts[1]),int(parts[2]))
        elif op=='md' and len(parts)==3 and parts[1].isdigit():self.move_times(actor,int(parts[1]),parts[2])
        elif op=='mt' and len(parts)==4 and parts[1].isdigit() and re.fullmatch(r'\d{4}',parts[3]):self.move_preview(actor,int(parts[1]),parts[2],parts[3])
        elif op=='mc' and len(parts)==4 and parts[1].isdigit() and re.fullmatch(r'\d{4}',parts[3]):
            r,created=self.db.reschedule(actor,int(parts[1]),parts[2],parts[3][:2]+':'+parts[3][2:],f'{actor}:{m.get("message_id")}:{q.get("data")}')
            self.api.send(actor,('Запись перенесена. Ожидайте подтверждения.\n' if created else 'Перенос уже выполнен.\n')+summary(r),[[btn('Мои записи','my')]])
        elif op=='xq' and len(parts)==2 and parts[1].isdigit():self.api.send(actor,'Отменить эту запись?',[[btn('Да, отменить','x:'+parts[1]),btn('Нет','my')]])
        elif op=='x' and len(parts)==2 and parts[1].isdigit():
            self.api.send(actor,'Запись отменена.\n'+summary(self.db.change(actor,int(parts[1]),'cancelled')),[[btn('Меню','home')]])
        elif op=='admin':self.admin_page(actor)
        elif op=='aw' and len(parts)==2 and parts[1] in ('0','1'):self.admin_week(actor,int(parts[1]))
        elif op=='a' and len(parts)==2:self.admin_day(actor,parts[1])
        elif op in ('ac','ar','ax') and len(parts)==2 and parts[1].isdigit():
            r=self.db.change(actor,int(parts[1]),{'ac':'confirmed','ar':'rejected','ax':'cancelled'}[op],as_admin=True)
            self.api.send(actor,summary(r),[[btn('Расписание','a:'+r['day'])]])
        else:raise BookingError('Кнопка устарела. Начните заново: /start')
    def handle(self,update):
        try:
            if 'message' in update:self.on_message(update['message'])
            elif 'callback_query' in update:self.on_callback(update['callback_query'])
        except BookingError as e:
            if 'message' in update:m=update['message']
            else:m=update.get('callback_query',{}).get('message') or {}
            chat=m.get('chat',{})
            if chat.get('type')=='private':self.api.send(chat['id'],str(e),[[btn('Меню','home')]])
    def flush(self):
        self.db.schedule_reminders()
        for event in self.db.pending_events():
            try:self.api.send(event['chat_id'],event['text'])
            except APIError as e:self.db.event_result(event['id'],False,e.code in (400,403),e.retry_after)
            else:self.db.event_result(event['id'],True)
    def run(self):
        print('BookingBot запущен. Для остановки Ctrl+C.')
        offset=self.db.get_offset()
        while True:
            try:
                self.flush()
                updates=self.api.call('getUpdates',offset=offset,timeout=20,allowed_updates=['message','callback_query']) or []
                for update in updates:
                    try:self.handle(update)
                    except APIError as e:
                        if e.code in (400,403): pass
                        else: raise
                    offset=update['update_id']+1
                    self.db.set_offset(offset)
            except APIError as e:
                if e.code==401:print('BOT_TOKEN отклонён. Проверьте токен.');return
                if e.code==409:print('Уже запущен другой экземпляр бота. Остановите его.');return
                print('Временная ошибка Telegram. Повтор позже.')
                time.sleep(max(5,min(120,e.retry_after or 5)))

def main():
    token=os.environ.get('BOT_TOKEN','')
    try:
        admin=int(os.environ.get('ADMIN_ID','0'))
        if admin<=0:raise ValueError()
    except ValueError:
        print('Задайте ADMIN_ID — числовой Telegram ID администратора.',file=sys.stderr);return 2
    try:api=Telegram(token)
    except ValueError as e:print(e,file=sys.stderr);return 2
    db=DB(os.environ.get('BOOKING_DB','booking.sqlite3'),admin_id=admin)
    try:Bot(db,api).run()
    except KeyboardInterrupt:print('Бот остановлен.')
    return 0
if __name__=='__main__':raise SystemExit(main())
