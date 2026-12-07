import unittest
from datetime import datetime
from io import BytesIO
from openpyxl import Workbook
from services.parser import read_card_reader, DateFormatConfirmation, parse_event_datetime


def sample(start, end, checkin):
    w=Workbook(); s=w.active; s.title='Attendance Raw Data'
    headers=['']*19
    for i,label in {0:'Event Start At',1:'Event End At',2:'Event Group',3:'Event ID',5:'Event Name',6:'Session Number',11:'Student ID',12:'Name',13:'Email',17:'Attendance Status',18:'Check-in at'}.items(): headers[i]=label
    s.append(headers); row=[None]*19
    for i,v in {0:start,1:end,2:'2026-27 Fall-1 (MSBA)',3:'sample',5:'ISOM 5510 - L2',6:1,11:'123',12:'Test',13:'test@example.com',17:'Present',18:checkin}.items(): row[i]=v
    s.append(row); b=BytesIO(); w.save(b); return b.getvalue()

class DateTests(unittest.TestCase):
    def test_confirmation(self):
        b=sample('11/02/2026 14:15','11/02/2026 17:35','11/02/2026 13:45')
        with self.assertRaises(DateFormatConfirmation): read_card_reader(b)
        self.assertEqual(str(read_card_reader(b,'MDY').date),'2026-11-02')
        self.assertEqual(str(read_card_reader(b,archived_date='2026-11-02').date),'2026-11-02')
    def test_default(self):
        b=sample('10/09/2026 14:15','10/09/2026 17:35','10/09/2026 13:45')
        self.assertEqual(str(read_card_reader(b).date),'2026-09-10')
    def test_native(self):
        b=sample(datetime(2026,11,2,14,15),datetime(2026,11,2,17,35),datetime(2026,11,2,13,45))
        self.assertEqual(str(read_card_reader(b).date),'2026-11-02')
    def test_invalid(self):
        with self.assertRaisesRegex(ValueError,'column A'):
            read_card_reader(sample('invalid','10/09/2026 17:35','10/09/2026 13:45'))
