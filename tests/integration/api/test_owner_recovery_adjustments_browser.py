import os,subprocess
from pathlib import Path
import pytest
from tests.integration.api.test_payment_correction_http import live_http
from tests.integration.api.test_owner_recovery_adjustments_http import prepare
from tests.unit.test_owner_recovery_adjustments import sample,paid,balances

@pytest.mark.skipif(not os.environ.get('RM_RUN_BROWSER'),reason='Requires installed Playwright/Edge')
def test_browser_decision_mobile_desktop(live_http,db_session,paid,tmp_path):
    s,i,v=prepare(db_session,paid)
    out=Path(os.environ.get('RM_BROWSER_OUTPUT',str(tmp_path/'browser')))/'recovery-adjustments'
    import json
    result=subprocess.run(['node','tests/frontend/owner_recovery_adjustments.cjs',str(live_http.base_url).rstrip('/'),str(i.id),json.dumps(v),str(out)],capture_output=True,text=True,timeout=300)
    assert result.returncode==0,result.stdout+result.stderr
    db_session.expire_all()
    assert balances.summary(db_session,s)['compensated']==30
