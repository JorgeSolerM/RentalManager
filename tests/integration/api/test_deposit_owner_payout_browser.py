"""Native form regression for the complete deposit-to-owner-payment circuit."""
import os,subprocess
from pathlib import Path
from decimal import Decimal as D
from uuid import uuid4
from datetime import date
import pytest
from sqlalchemy import select,func
from backend.models import Payment
from backend.models.owner_settlement import ExpenseCategory,OwnerSettlement,OwnerPayout
from backend.services.expense_service import ExpenseService
from backend.services.booking_economic_service import BookingEconomicService
from tests.integration.api.test_payment_correction_http import live_http
from tests.integration.api.test_deposit_owner_payout_regression import deposit,configure,B,F

@pytest.mark.skipif(not os.environ.get('RM_RUN_BROWSER'),reason='Requires installed Playwright and Edge')
def test_native_deposit_application_refund_settlement_and_payout(live_http,db_session,deposit,tmp_path):
    db=db_session;b,c,p,a=deposit
    configure(db,b,p,owners=2,fee='10')
    cat=ExpenseCategory(code='SYN-BROWSER',name='Synthetic maintenance',active=True);db.add(cat);db.commit()
    E=ExpenseService();item=E.create(db,property_id=b.room.property_id,category_id=cat.id,expense_date=date(2026,1,2),concept='Synthetic maintenance',base_amount='20',vat_rate='0',withholding_rate='0',request_key=str(uuid4()))
    E.pay(db,item.id,effective_date=date(2026,1,2),amount='20',paid_by='manager',request_key=str(uuid4()))
    out=Path(os.environ.get('RM_BROWSER_OUTPUT',str(tmp_path/'browser')))/'deposit-payout'
    r=subprocess.run(['node','tests/frontend/deposit_owner_payout.cjs',str(live_http.base_url).rstrip('/'),str(b.id),str(b.room.property_id),str(out)],capture_output=True,text=True,timeout=300)
    assert r.returncode==0,r.stdout+r.stderr
    db.expire_all();d=BookingEconomicService().deposits(db,b.id)['summary']
    assert (d['held'],d['pending_return'],d['applied'],d['refunded'])==(0,0,100,200)
    assert F.booking_summary(db,b.id).outstanding_balance==0
    assert db.scalar(select(func.count()).select_from(Payment).where(Payment.direction=='receipt'))==1
    assert sum(db.scalars(select(OwnerPayout.amount)),D(0))==70
    for s in db.scalars(select(OwnerSettlement)):
        assert s.status=='closed' and D(s.snapshot['totals']['payout_due'])==35
        assert B.summary(db,s)['remaining']==0
