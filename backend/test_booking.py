import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from core import DB, BookingError, MSK
from bot import Bot

NOW=datetime(2027,1,1,9,0,tzinfo=MSK)
class FakeTelegram:
    def __init__(self):self.messages=[];self.answers=[]
    def send(self,chat,text,rows=None):self.messages.append((chat,text,rows))
    def answer(self,id,text=None):self.answers.append((id,text))

class BookingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.current=NOW
        self.db=DB(Path(self.temp.name)/'test.sqlite',admin_id=999,clock=lambda:self.current)
    def tearDown(self):self.temp.cleanup()
    def create(self,chat=123,hour='11:00',key='key',day='2027-01-02'):
        return self.db.create(chat,'intro',day,hour,key)
    def test_create_idempotent(self):
        a,created=self.create();b,again=self.create()
        self.assertTrue(created);self.assertFalse(again);self.assertEqual(a,b);self.assertEqual(len(self.db.my_bookings(123)),1)
        self.assertNotIn('11:00',self.db.slots('2027-01-02'))
    def test_collision_concurrent(self):
        def attempt(i):
            try:return self.create(chat=i+10,key='r'+str(i))[1]
            except BookingError:return False
        with ThreadPoolExecutor(max_workers=8) as pool:
            result=list(pool.map(attempt,range(8)))
        self.assertEqual(sum(result),1)
    def test_authorization_and_cancel(self):
        r,_=self.create()
        with self.assertRaises(BookingError): self.db.change(456,r['id'],'cancelled')
        with self.assertRaises(BookingError): self.db.change(123,r['id'],'confirmed',True)
        self.db.change(999,r['id'],'confirmed',True)
        self.db.change(123,r['id'],'cancelled')
        self.assertIn('11:00',self.db.slots('2027-01-02'))
    def test_block_unblock(self):
        self.db.block(999,'2027-01-02','11:00',True)
        with self.assertRaises(BookingError):self.create()
        self.db.block(999,'2027-01-02','11:00',False)
        self.create()
        with self.assertRaises(BookingError):self.db.block(999,'2027-01-02','11:00',True)
    def test_bad_values_and_past(self):
        for day,hour in [('2027-01-01','08:00'),('2026-12-31','11:00'),('2027-01-18','11:00'),('bad','11:00')]:
            with self.assertRaises(BookingError):self.create(day=day,hour=hour)
    def test_reminder_once_and_cancel(self):
        r,_=self.create()
        self.db.change(999,r['id'],'confirmed',True)
        self.current=NOW+timedelta(days=1,minutes=5)
        self.db.schedule_reminders();self.db.schedule_reminders()
        pending=self.db.pending_events()
        self.assertEqual(sum(x['event_key'].startswith('reminder2') for x in pending),1)
        reminder=next(x for x in pending if x['event_key'].startswith('reminder2'))
        self.db.change(123,r['id'],'cancelled')
        self.assertNotIn(reminder['id'],[x['id'] for x in self.db.pending_events()])
    def test_outbox_retry(self):
        self.create();event=self.db.pending_events()[0]
        self.db.event_result(event['id'],False,retry_after=60)
        self.assertEqual(self.db.pending_events(),[])
        self.current=NOW+timedelta(seconds=61)
        self.assertEqual(len(self.db.pending_events()),1)
        self.db.event_result(event['id'],True)
        self.assertEqual(self.db.pending_events(),[])
    def test_offset_persists(self):
        self.db.set_offset(321);other=DB(self.db.path,999)
        self.assertEqual(other.get_offset(),321)
    def test_callback_idempotent(self):
        fake=FakeTelegram();bot=Bot(self.db,fake)
        q={'id':'mock','from':{'id':123},'message':{'chat':{'id':123,'type':'private'},'message_id':7},'data':'c:intro:2027-01-02:1100'}
        bot.handle({'callback_query':q});bot.handle({'callback_query':q})
        self.assertEqual(len(self.db.my_bookings(123)),1)
        self.assertIn('Заявка отправлена',fake.messages[0][1]);self.assertIn('уже существует',fake.messages[1][1])
    def test_admin_callback_access(self):
        fake=FakeTelegram();bot=Bot(self.db,fake);r,_=self.create()
        q={'id':'mock','from':{'id':123},'message':{'chat':{'id':123,'type':'private'},'message_id':7},'data':f'ac:{r["id"]}'}
        bot.handle({'callback_query':q})
        self.assertEqual(self.db.my_bookings(123)[0]['status'],'pending')
        self.assertIn('администратору',fake.messages[-1][1])
    def test_week_report_matches_capacity_and_status(self):
        r,_=self.create();self.db.change(999,r['id'],'confirmed',True)
        self.create(hour='12:00',key='next')
        self.db.block(999,'2027-01-02','13:00',True)
        report=self.db.week_report(999)
        self.assertEqual(len(report),7)
        self.assertEqual(report[1],{'day':'2027-01-02','capacity':9,'confirmed':1,'pending':1,'revenue':800})
        self.assertEqual(sum(d['revenue'] for d in self.db.week_report(999,1)),0)
        with self.assertRaises(BookingError):self.db.week_report(123)
        self.db.change(123,r['id'],'cancelled')
        self.assertEqual(self.db.week_report(999)[1]['revenue'],0)
    def test_week_command_and_access(self):
        fake=FakeTelegram();bot=Bot(self.db,fake)
        for actor in (999,123):
            bot.handle({'message':{'chat':{'id':actor,'type':'private'},'from':{'id':actor},'text':'/week'}})
        self.assertIn('Стоимость подтверждённых',fake.messages[0][1])
        self.assertIn('администратору',fake.messages[1][1])
    def test_move_atomic_and_idempotent(self):
        old,_=self.create()
        self.db.change(999,old['id'],'confirmed',True)
        self.create(chat=555,hour='12:00',key='other')
        self.db.block(999,'2027-01-02','13:00',True)
        for h in ('12:00','13:00','11:00'):
            with self.assertRaises(BookingError):self.db.reschedule(123,old['id'],'2027-01-02',h,'move')
        self.assertEqual(self.db.my_bookings(123)[0]['status'],'confirmed')
        with self.assertRaises(BookingError):self.db.reschedule(555,old['id'],'2027-01-02','14:00','move')
        r,created=self.db.reschedule(123,old['id'],'2027-01-02','14:00','move')
        self.assertTrue(created);self.assertEqual(r['status'],'pending')
        self.assertIn('11:00',self.db.slots('2027-01-02'));self.assertNotIn('14:00',self.db.slots('2027-01-02'))
        self.assertEqual(self.db.reschedule(123,old['id'],'2027-01-02','14:00','move'),(r,False))
        self.assertEqual(len(self.db.my_bookings(123)),2)
    def test_move_reminder_suppressed(self):
        old,_=self.create()
        self.db.change(999,old['id'],'confirmed',True)
        self.current=NOW+timedelta(days=1,minutes=5)
        self.db.schedule_reminders()
        self.assertTrue(any(e['event_key'].startswith('reminder2') for e in self.db.pending_events()))
        self.db.reschedule(123,old['id'],'2027-01-02','14:00','move')
        self.assertFalse(any(e['event_key'].startswith('reminder2') for e in self.db.pending_events()))
    def test_move_callback_replay(self):
        old,_=self.create();fake=FakeTelegram();bot=Bot(self.db,fake)
        q={'id':'mock','from':{'id':123},'message':{'chat':{'id':123,'type':'private'},'message_id':9},'data':f'mc:{old["id"]}:2027-01-02:1400'}
        bot.handle({'callback_query':q});bot.handle({'callback_query':q})
        self.assertEqual(len(self.db.my_bookings(123)),2)
        self.assertIn('Запись перенесена',fake.messages[0][1]);self.assertIn('уже выполнен',fake.messages[1][1])
    def test_group_ignored(self):
        fake=FakeTelegram();bot=Bot(self.db,fake);bot.handle({'message':{'chat':{'id':123,'type':'group'},'from':{'id':123},'text':'/start'}})
        self.assertEqual(fake.messages,[])
if __name__=='__main__':unittest.main()
