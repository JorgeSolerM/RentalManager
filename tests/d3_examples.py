"""Synthetic booking only, independent of the economic review environment."""
from datetime import date, datetime
from backend.models.property import Property
from backend.models.room import Room
from backend.models.booking import Booking
from backend.models.person import Person
from backend.models.booking_party import BookingParty
from backend.models.booking_financial_terms import BookingFinancialTerms
from backend.services import document_service as library
from backend.services.room_contract_service import FAMILY


def seed_booking(db):
    prop=Property(name='Finca ficticia D3',address='Calle de Ejemplo 100, Ciudad Sintética',city='Ciudad Sintética',owner='Arrendador de Ejemplo',active=True)
    db.add(prop);db.flush()
    room=Room(property_id=prop.id,code='DEMO-D3',base_price=999,active=True);db.add(room);db.flush()
    booking=Booking(room_id=room.id,check_in=date(2027,1,1),check_out=date(2027,5,1),price=1200,origin='flatio')
    person=Person(full_name='Inquilina Sintética D3',document_type='other',document_number='DEMO-NO-REAL',email='demo@example.invalid',address_line='Domicilio de prueba')
    db.add_all([booking,person]);db.flush()
    db.add(BookingParty(booking_id=booking.id,person_id=person.id,role='tenant'))
    db.add(BookingFinancialTerms(booking_id=booking.id,version=1,effective_from=booking.check_in,monthly_rent=600,deposit_agreed=300,currency='EUR',usual_due_day=5,status='confirmed',confirmed_at=datetime.now()))
    db.commit();return booking


def seed_test_library(db):
    for i in range(1,28):
        for variant in range(1,3 if i in (7,27) else 2):
            library.save_version(db,kind='clause',name=f'c{i:02}',variant=f'v{variant}',language='es',title=f'Grupo sintético {i}',category='d3_review',payload={'blocks':[{'type':'paragraph','text':'Texto de prueba sin valor jurídico para {{tenant.name}}.'}],'provenance':{'sources':[{'document':'SYNTHETIC'}]}})
    library.save_version(db,kind='family',name=FAMILY,variant='standard',language='es',title='Prueba sintética D3',category='d3_review',payload={'synthetic':True,'slots':[{'key':f'c{i:02}','required':False,'order':i} for i in range(1,28)]})
    db.commit()
