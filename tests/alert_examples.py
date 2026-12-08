"""Synthetic alert fixtures; never use the economic validation environment."""
from datetime import date,datetime,timedelta
from backend.models import Property,Room,Booking,Person,BookingParty
from backend.services.financial_service import FinancialService
T=date(2026,12,8)
F=FinancialService()
def booking(db,start=None,end=None,name='Inquilina Sintética Alertas'):
 prop=Property(name='Finca de demostración',address='Calle Ficticia 10',city='Ciudad Sintética',owner='Ejemplo',active=True);db.add(prop);db.flush()
 room=Room(property_id=prop.id,code='DEMO-AL',base_price=999,active=True);db.add(room);db.flush()
 b=Booking(room_id=room.id,check_in=start or T+timedelta(days=7),check_out=end or T+timedelta(days=30),origin='manual',price=12345)
 person=Person(full_name=name,email='demo@example.invalid');db.add_all([b,person]);db.flush();db.add(BookingParty(booking_id=b.id,person_id=person.id,role='tenant'));db.commit();return b

def charge(db,b,kind='rent',amount='600',due=None,posted=True):
 result=F.create_charge(db,b.id,kind,'Dato sintético de prueba',due or T-timedelta(days=1),amount);assert result.success,result
 c=result.data
 if posted:assert F.post_charge(db,c.id).success
 db.expire_all();return c

def pay(db,b,c,amount):
 p=F.create_payment(db,b.id,T-timedelta(days=2),amount,'receipt','bank_transfer').data;assert F.post_payment(db,p.id).success
 a=F.allocate(db,p.id,c.id,amount);assert a.success,a
 db.expire_all();return a.data


def operation_values(*args,**kwargs):
 from tests.integration.api.test_audit_remediation import values
 return {**values(*args,**kwargs),'effective_date':T.isoformat()}
