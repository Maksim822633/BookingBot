"""BookingBot reservation engine. No network or third-party dependencies."""
from __future__ import annotations
from datetime import datetime, date, time, timedelta, timezone
from pathlib import Path
from contextlib import contextmanager
import sqlite3

MSK = timezone(timedelta(hours=3), 'MSK')
SERVICES = {
    'intro': ('Вводное занятие', 800),
    'consult': ('Консультация', 1000),
    'personal': ('Персональная тренировка', 1500),
}
HOURS = tuple(f'{h:02d}:00' for h in range(10,20))
STATUS = {'pending':'Ожидает','confirmed':'Подтверждена','cancelled':'Отменена','rejected':'Отклонена'}

class BookingError(Exception): pass

def now_msk():
    return datetime.now(MSK)

def slot_dt(day, hour):
    try:
        if hour not in HOURS: raise ValueError()
        d=date.fromisoformat(day)
        return datetime.combine(d,time.fromisoformat(hour),MSK)
    except (TypeError, ValueError):
        raise BookingError('Некорректная дата или время.') from None

def validate_slot(day,hour,now):
    dt=slot_dt(day,hour)
    if dt <= now or dt.date() > now.date()+timedelta(days=13):
        raise BookingError('Запись доступна только на будущие слоты ближайших 14 дней.')
    return dt

def summary(r):
    return f"BK-{r['id']:04d} · {SERVICES[r['service']][0]}\n{r['day']} в {r['hour']} МСК\n{SERVICES[r['service']][1]} ₽ · 60 мин · {STATUS[r['status']]}"

class DB:
    def __init__(self,path,admin_id=0,clock=now_msk):
        self.path=Path(path);self.admin_id=int(admin_id);self.clock=clock
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as c:
            c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                service TEXT NOT NULL,
                day TEXT NOT NULL,
                hour TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('pending','confirmed','cancelled','rejected')),
                request_key TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_active_slot ON bookings(day,hour)
                WHERE status IN ('pending','confirmed');
            CREATE TABLE IF NOT EXISTS blocked (day TEXT NOT NULL, hour TEXT NOT NULL, PRIMARY KEY(day,hour));
            CREATE TABLE IF NOT EXISTS outbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT, event_key TEXT NOT NULL UNIQUE,
                chat_id INTEGER NOT NULL, text TEXT NOT NULL,
                sent INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
                next_try REAL NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.path,timeout=10)
        c.row_factory=sqlite3.Row
        try:
            with c:
                yield c
        finally:
            c.close()
    def queue(self,c,event_key,chat_id,text):
        if chat_id:
            c.execute('INSERT OR IGNORE INTO outbox(event_key,chat_id,text) VALUES(?,?,?)',(event_key,chat_id,text))
    def slots(self,day):
        with self.connect() as c:
            busy={r['hour'] for r in c.execute("SELECT hour FROM bookings WHERE day=? AND status IN ('pending','confirmed')",(day,))}
            busy.update(r['hour'] for r in c.execute('SELECT hour FROM blocked WHERE day=?',(day,)))
        result=[]
        for h in HOURS:
            try: validate_slot(day,h,self.clock())
            except BookingError: continue
            if h not in busy: result.append(h)
        return result
    def create(self,chat_id,service,day,hour,request_key):
        if service not in SERVICES: raise BookingError('Неизвестная услуга.')
        now=self.clock()
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            prev=c.execute('SELECT * FROM bookings WHERE request_key=? AND chat_id=?',(request_key,chat_id)).fetchone()
            if prev: return dict(prev),False
            validate_slot(day,hour,now)
            if c.execute('SELECT 1 FROM blocked WHERE day=? AND hour=?',(day,hour)).fetchone():
                raise BookingError('Слот закрыт администратором.')
            try:
                cur=c.execute("INSERT INTO bookings(chat_id,service,day,hour,status,request_key,created_at) VALUES(?,?,?,?,'pending',?,?)",(chat_id,service,day,hour,request_key,now.isoformat()))
            except sqlite3.IntegrityError:
                raise BookingError('Это время уже занято. Выберите другое.') from None
            r=dict(c.execute('SELECT * FROM bookings WHERE id=?',(cur.lastrowid,)).fetchone())
            self.queue(c,f"new:{r['id']}",self.admin_id,"Новая заявка:\n"+summary(r)+f"\nОткройте /day {day}")
            return r,True
    def movable(self,actor,booking_id):
        """Read an active booking belonging to the caller."""
        with self.connect() as c:
            r=c.execute('SELECT * FROM bookings WHERE id=? AND chat_id=?',(booking_id,actor)).fetchone()
        if not r or r['status'] not in ('pending','confirmed') or slot_dt(r['day'],r['hour'])<=self.clock():
            raise BookingError('Запись недоступна для переноса.')
        return dict(r)
    def reschedule(self,actor,booking_id,day,hour,request_key):
        """Create a replacement and cancel the original in one transaction."""
        now=self.clock()
        key=f'move:{booking_id}:{request_key}'
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            old=c.execute('SELECT * FROM bookings WHERE id=? AND chat_id=?',(booking_id,actor)).fetchone()
            if not old:raise BookingError('Запись не найдена.')
            prior=c.execute('SELECT * FROM bookings WHERE request_key=? AND chat_id=?',(key,actor)).fetchone()
            if prior:return dict(prior),False
            if old['status'] not in ('pending','confirmed') or slot_dt(old['day'],old['hour'])<=now:
                raise BookingError('Запись уже недоступна для переноса.')
            validate_slot(day,hour,now)
            if (old['day'],old['hour'])==(day,hour):
                raise BookingError('Выберите другое время.')
            if c.execute('SELECT 1 FROM blocked WHERE day=? AND hour=?',(day,hour)).fetchone():
                raise BookingError('Слот закрыт; исходная запись сохранена.')
            try:
                cur=c.execute("INSERT INTO bookings(chat_id,service,day,hour,status,request_key,created_at) VALUES(?,?,?,?,'pending',?,?)",(actor,old['service'],day,hour,key,now.isoformat()))
            except sqlite3.IntegrityError:
                raise BookingError('Это время занято; исходная запись сохранена.') from None
            c.execute("UPDATE bookings SET status='cancelled' WHERE id=?",(booking_id,))
            c.execute("UPDATE outbox SET sent=1 WHERE sent=0 AND event_key IN (?,?)",(f'reminder24:{booking_id}',f'reminder2:{booking_id}'))
            r=dict(c.execute('SELECT * FROM bookings WHERE id=?',(cur.lastrowid,)).fetchone())
            self.queue(c,f"move:{r['id']}",self.admin_id,f"Перенос BK-{booking_id:04d} → BK-{r['id']:04d}. Новое время требует подтверждения.\n"+summary(r))
            return r,True
    def my_bookings(self,chat_id):
        with self.connect() as c:
            return [dict(r) for r in c.execute('SELECT * FROM bookings WHERE chat_id=? ORDER BY day DESC,hour DESC,id DESC LIMIT 20',(chat_id,))]
    def day_bookings(self,actor,day):
        self.admin(actor)
        slot_dt(day,HOURS[0])
        with self.connect() as c:
            return [dict(r) for r in c.execute('SELECT * FROM bookings WHERE day=? ORDER BY hour,id',(day,))]
    def week_report(self,actor,week=0):
        self.admin(actor)
        if week not in (0,1): raise BookingError('Доступны ближайшие две недели.')
        now=self.clock()
        base=now.date()+timedelta(days=7*week)
        days=[(base+timedelta(days=i)).isoformat() for i in range(7)]
        with self.connect() as c:
            c.execute('BEGIN')
            bookings=c.execute("SELECT * FROM bookings WHERE day BETWEEN ? AND ? AND status IN ('pending','confirmed')",(days[0],days[-1])).fetchall()
            blocks={(r['day'],r['hour']) for r in c.execute('SELECT day,hour FROM blocked WHERE day BETWEEN ? AND ?',(days[0],days[-1]))}
        data=[]
        for day in days:
            capacity=sum(slot_dt(day,h)>now and (day,h) not in blocks for h in HOURS)
            active=[r for r in bookings if r['day']==day and slot_dt(day,r['hour'])>now]
            confirmed=[r for r in active if r['status']=='confirmed']
            data.append({'day':day,'capacity':capacity,'confirmed':len(confirmed),'pending':len(active)-len(confirmed),'revenue':sum(SERVICES[r['service']][1] for r in confirmed)})
        return data
    def admin(self,actor):
        if not self.admin_id or actor!=self.admin_id:
            raise BookingError('Действие доступно только администратору.')
    def change(self,actor,booking_id,new,as_admin=False):
        if as_admin: self.admin(actor)
        elif new!='cancelled': raise BookingError('Недоступная операция.')
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT * FROM bookings WHERE id=?',(booking_id,)).fetchone()
            if not row or (not as_admin and row['chat_id']!=actor):
                raise BookingError('Запись не найдена.')
            r=dict(row)
            if slot_dt(r['day'],r['hour'])<=self.clock(): raise BookingError('Время занятия уже прошло.')
            allowed={'pending':{'confirmed','rejected','cancelled'},'confirmed':{'cancelled'}}
            if new not in allowed.get(r['status'],set()): raise BookingError('Статус уже изменён или действие недоступно.')
            c.execute('UPDATE bookings SET status=? WHERE id=?',(new,booking_id))
            r['status']=new
            target=r['chat_id'] if as_admin else self.admin_id
            self.queue(c,f"status:{booking_id}:{new}",target,"Статус записи обновлён:\n"+summary(r))
            return r
    def block(self,actor,day,hour,enabled):
        self.admin(actor);validate_slot(day,hour,self.clock())
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            if enabled:
                if c.execute("SELECT 1 FROM bookings WHERE day=? AND hour=? AND status IN ('pending','confirmed')",(day,hour)).fetchone():
                    raise BookingError('Слот уже занят действующей записью.')
                c.execute('INSERT OR IGNORE INTO blocked(day,hour) VALUES(?,?)',(day,hour))
            else: c.execute('DELETE FROM blocked WHERE day=? AND hour=?',(day,hour))
    def schedule_reminders(self):
        now=self.clock()
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            rows=c.execute("SELECT * FROM bookings WHERE status='confirmed' AND day>=?",(now.date().isoformat(),)).fetchall()
            for r in rows:
                remaining=slot_dt(r['day'],r['hour'])-now
                if timedelta(0)<remaining<=timedelta(hours=2):
                    # Suppress the older 24h reminder once its window has passed.
                    c.execute("UPDATE outbox SET sent=1 WHERE sent=0 AND event_key=?",(f"reminder24:{r['id']}",))
                    self.queue(c,f"reminder2:{r['id']}",r['chat_id'],"Напоминание: занятие менее чем через 2 часа.\n"+summary(r))
                elif timedelta(hours=2)<remaining<=timedelta(hours=24):
                    self.queue(c,f"reminder24:{r['id']}",r['chat_id'],"Напоминание: до занятия менее суток.\n"+summary(r))
    def pending_events(self,limit=20):
        with self.connect() as c:
            # Drop queued reminders for cancelled or past appointments.
            now=self.clock()
            for row in c.execute("SELECT id,event_key FROM outbox WHERE sent=0 AND event_key LIKE 'reminder%:%'").fetchall():
                booking_id=int(row['event_key'].split(':')[1]);r=c.execute('SELECT * FROM bookings WHERE id=?',(booking_id,)).fetchone()
                if not r or r['status']!='confirmed' or slot_dt(r['day'],r['hour'])<=now:
                    c.execute('UPDATE outbox SET sent=1 WHERE id=?',(row['id'],))
            return [dict(r) for r in c.execute('SELECT * FROM outbox WHERE sent=0 AND next_try<=? ORDER BY id LIMIT ?',(now.timestamp(),limit))]
    def event_result(self,id,ok,permanent=False,retry_after=None):
        with self.connect() as c:
            r=c.execute('SELECT attempts FROM outbox WHERE id=?',(id,)).fetchone()
            if not r:return
            if ok or permanent:
                c.execute('UPDATE outbox SET sent=1,attempts=attempts+1 WHERE id=?',(id,))
            else:
                delay=max(5,min(3600,int(retry_after or (2**min(10,r['attempts']+1))*5)))
                c.execute('UPDATE outbox SET attempts=attempts+1,next_try=? WHERE id=?',(self.clock().timestamp()+delay,id))
    def get_offset(self):
        with self.connect() as c:
            row=c.execute("SELECT value FROM settings WHERE key='offset'").fetchone()
            return int(row['value']) if row else 0
    def set_offset(self,offset):
        with self.connect() as c:
            c.execute("INSERT INTO settings(key,value) VALUES('offset',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(str(offset),))
