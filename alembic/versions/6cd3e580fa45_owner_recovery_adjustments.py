"""Add immutable post-recovery decisions; no historical cash or settlement edits."""
from alembic import op
import sqlalchemy as sa
revision = '6cd3e580fa45'
down_revision = '5bc2d479ef34'
branch_labels = None
depends_on = None

DDL = [
    """CREATE TABLE owner_recovery_adjustments (
	id INTEGER NOT NULL, 
	recovery_id INTEGER NOT NULL, 
	owner_id INTEGER NOT NULL, 
	loss_id INTEGER, 
	responsibility_id INTEGER, 
	authorization_id INTEGER, 
	authorization_limit NUMERIC(12, 2), 
	reversals JSON NOT NULL, 
	amount NUMERIC(12, 2) NOT NULL, 
	reason TEXT NOT NULL, 
	evidence TEXT NOT NULL, 
	operator_id VARCHAR(160), 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	before_state JSON NOT NULL, 
	after_state JSON NOT NULL, 
	request_key VARCHAR(36) NOT NULL, 
	fingerprint VARCHAR(64) NOT NULL, 
	reviewed_state VARCHAR(64) NOT NULL, 
	PRIMARY KEY (id), 
	CHECK (amount > 0), 
	CHECK (length(trim(reason))>0 AND length(trim(evidence))>0), 
	CHECK ((loss_id IS NULL AND responsibility_id IS NULL AND authorization_id IS NULL) OR (loss_id IS NOT NULL AND responsibility_id IS NOT NULL)), 
	CHECK ((authorization_id IS NULL AND authorization_limit IS NULL) OR (authorization_id IS NOT NULL AND authorization_limit IS NOT NULL AND authorization_limit >= 0)), 
	CHECK (json_valid(reversals) AND json_type(reversals)='object'), 
	FOREIGN KEY(recovery_id) REFERENCES owner_transfer_recoveries (id) ON DELETE RESTRICT, 
	FOREIGN KEY(owner_id) REFERENCES owners (id) ON DELETE RESTRICT, 
	FOREIGN KEY(loss_id) REFERENCES owner_transfer_regularizations (id) ON DELETE RESTRICT, 
	FOREIGN KEY(responsibility_id) REFERENCES owner_transfer_regularizations (id) ON DELETE RESTRICT, 
	FOREIGN KEY(authorization_id) REFERENCES owner_loss_compensation_authorizations (id) ON DELETE RESTRICT, 
	UNIQUE (request_key)
)""",
    """CREATE INDEX ix_owner_recovery_adjustments_owner_id ON owner_recovery_adjustments (owner_id)""",
    """CREATE INDEX ix_owner_recovery_adjustments_recovery_id ON owner_recovery_adjustments (recovery_id)""",
    """CREATE INDEX ix_owner_recovery_adjustments_loss_id ON owner_recovery_adjustments (loss_id)"""
]

TRIGGERS = {
    'recovery_adjustment_parent': """CREATE TRIGGER recovery_adjustment_parent BEFORE INSERT ON owner_recovery_adjustments BEGIN
    SELECT CASE WHEN NOT EXISTS (
      SELECT 1 FROM owner_transfer_recoveries r JOIN owner_transfer_incidents i ON i.id=r.incident_id
      WHERE r.id=NEW.recovery_id AND i.receipt_accredited=0
      AND (SELECT SUM(x.amount) FROM owner_transfer_recoveries x WHERE x.incident_id=r.incident_id AND x.id<=r.id)>
          (SELECT CAST(json_extract(l.before_state,'$.recovered') AS NUMERIC) FROM owner_transfer_regularizations l WHERE l.incident_id=i.id AND l.kind='recognize' ORDER BY l.id LIMIT 1)
      AND ROUND(NEW.amount+COALESCE((SELECT SUM(d.amount) FROM owner_recovery_adjustments d WHERE d.recovery_id=r.id AND d.owner_id=NEW.owner_id),0),2)<=
          CAST(COALESCE(json_extract((SELECT a.allocations FROM owner_recovery_attributions a WHERE a.recovery_id=r.id),'$."'||NEW.owner_id||'"'),json_extract(r.allocations,'$."'||NEW.owner_id||'"'),0) AS NUMERIC)
    ) THEN RAISE(ABORT,'invalid_recovery_allocation') END;
    SELECT CASE WHEN NEW.loss_id IS NOT NULL AND NOT EXISTS (
      SELECT 1 FROM owner_transfer_regularizations l JOIN owner_transfer_regularizations resp ON resp.id=NEW.responsibility_id
      JOIN owner_transfer_recoveries r ON r.id=NEW.recovery_id
      WHERE l.id=NEW.loss_id AND l.kind='recognize' AND l.incident_id=r.incident_id
      AND resp.id=COALESCE((SELECT x.id FROM owner_transfer_regularizations x WHERE x.loss_id=l.id),l.id)
      AND (resp.responsible!='owner' OR resp.responsible_owner_id=NEW.owner_id)
      AND (SELECT SUM(x.amount) FROM owner_transfer_recoveries x WHERE x.incident_id=r.incident_id AND x.id<=r.id)>CAST(json_extract(l.before_state,'$.recovered') AS NUMERIC)
      AND ROUND(NEW.amount+COALESCE((SELECT SUM(d.amount) FROM owner_recovery_adjustments d WHERE d.loss_id=l.id),0),2)<=l.amount
    ) THEN RAISE(ABORT,'invalid_loss_reduction') END;
    SELECT CASE WHEN EXISTS (
      SELECT 1 FROM owner_transfer_recoveries r JOIN owner_transfer_incidents i ON i.id=r.incident_id
      WHERE r.id=NEW.recovery_id AND ROUND(
        COALESCE((SELECT SUM(l.amount) FROM owner_transfer_regularizations l WHERE l.incident_id=i.id AND l.kind='recognize'),0)
        -COALESCE((SELECT SUM(d.amount) FROM owner_recovery_adjustments d JOIN owner_transfer_recoveries x ON x.id=d.recovery_id WHERE x.incident_id=i.id AND d.loss_id IS NOT NULL),0)
        -CASE WHEN NEW.loss_id IS NOT NULL THEN NEW.amount ELSE 0 END,2)>
      ROUND(i.affected_amount-NEW.amount
        -COALESCE((SELECT CAST(json_extract(l.before_state,'$.recovered') AS NUMERIC) FROM owner_transfer_regularizations l WHERE l.incident_id=i.id AND l.kind='recognize' ORDER BY l.id LIMIT 1),0)
        -COALESCE((SELECT SUM(d.amount) FROM owner_recovery_adjustments d JOIN owner_transfer_recoveries x ON x.id=d.recovery_id WHERE x.incident_id=i.id),0),2)
    ) THEN RAISE(ABORT,'unbacked_residual_loss') END;
    SELECT CASE WHEN COALESCE(NEW.authorization_id,0)!=COALESCE((SELECT a.id FROM owner_loss_compensation_authorizations a WHERE a.loss_id=NEW.loss_id),0)
      THEN RAISE(ABORT,'missing_compensation_review') END;
    SELECT CASE WHEN NEW.authorization_id IS NULL AND NEW.reversals!='{}' THEN RAISE(ABORT,'unexpected_reversal') END;
    SELECT CASE WHEN NEW.authorization_id IS NOT NULL AND NOT EXISTS (
      SELECT 1 FROM owner_loss_compensation_authorizations a JOIN owner_transfer_regularizations l ON l.id=a.loss_id
      WHERE a.id=NEW.authorization_id AND a.loss_id=NEW.loss_id AND a.owner_id=NEW.owner_id
      AND NEW.authorization_limit<=MIN(a.amount,l.amount-NEW.amount-COALESCE((SELECT SUM(d.amount) FROM owner_recovery_adjustments d WHERE d.loss_id=l.id),0),
        COALESCE((SELECT MIN(d.authorization_limit) FROM owner_recovery_adjustments d WHERE d.authorization_id=a.id),a.amount))
    ) THEN RAISE(ABORT,'invalid_effective_limit') END;
    SELECT CASE WHEN EXISTS (
      SELECT 1 FROM json_each(NEW.reversals) j LEFT JOIN owner_loss_compensation_applications a ON CAST(a.id AS TEXT)=j.key
      WHERE a.id IS NULL OR a.authorization_id!=NEW.authorization_id OR CAST(j.value AS NUMERIC)<=0
      OR ROUND(CAST(j.value AS NUMERIC)+COALESCE((SELECT SUM(CAST(k.value AS NUMERIC)) FROM owner_recovery_adjustments d,json_each(d.reversals) k WHERE k.key=j.key),0),2)>a.amount
    ) THEN RAISE(ABORT,'invalid_application_reversal') END;
    SELECT CASE WHEN COALESCE((SELECT SUM(CAST(j.value AS NUMERIC)) FROM json_each(NEW.reversals) j),0)>NEW.amount THEN RAISE(ABORT,'reversal_exceeds_recovery') END;
    SELECT CASE WHEN NEW.authorization_id IS NOT NULL AND ROUND(COALESCE((SELECT SUM(CAST(j.value AS NUMERIC)) FROM json_each(NEW.reversals) j),0),2)!=
      ROUND(MAX(0,COALESCE((SELECT SUM(a.amount) FROM owner_loss_compensation_applications a WHERE a.authorization_id=NEW.authorization_id),0)-
        COALESCE((SELECT SUM(CAST(j.value AS NUMERIC)) FROM owner_recovery_adjustments d,json_each(d.reversals) j WHERE d.authorization_id=NEW.authorization_id),0)-NEW.authorization_limit),2)
      THEN RAISE(ABORT,'incomplete_application_reversal') END;
    END""",
    'loss_comp_effective_authorization': """CREATE TRIGGER loss_comp_effective_authorization BEFORE INSERT ON owner_loss_compensation_authorizations
    WHEN NEW.amount>ROUND((SELECT amount FROM owner_transfer_regularizations WHERE id=NEW.loss_id)-COALESCE((SELECT SUM(amount) FROM owner_recovery_adjustments WHERE loss_id=NEW.loss_id),0),2)
    BEGIN SELECT RAISE(ABORT,'authorization_exceeds_residual_loss'); END""",
    'loss_comp_effective_application': """CREATE TRIGGER loss_comp_effective_application BEFORE INSERT ON owner_loss_compensation_applications
    WHEN NOT EXISTS (
      SELECT 1 FROM owner_loss_compensation_authorizations a JOIN owner_settlements s ON s.id=NEW.settlement_id
      JOIN owner_transfer_regularizations l ON l.id=a.loss_id
      WHERE a.id=NEW.authorization_id AND a.owner_id=NEW.owner_id AND s.owner_id=NEW.owner_id AND s.status='closed'
      AND EXISTS(SELECT 1 FROM json_each(a.settlement_ids) j WHERE j.value=s.id)
      AND ROUND(NEW.amount+COALESCE((SELECT SUM(x.amount) FROM owner_loss_compensation_applications x WHERE x.authorization_id=a.id),0)-
        COALESCE((SELECT SUM(CAST(j.value AS NUMERIC)) FROM owner_recovery_adjustments d,json_each(d.reversals) j WHERE d.authorization_id=a.id),0),2)
        <=MIN(a.amount,l.amount-COALESCE((SELECT SUM(d.amount) FROM owner_recovery_adjustments d WHERE d.loss_id=l.id),0),COALESCE((SELECT MIN(d.authorization_limit) FROM owner_recovery_adjustments d WHERE d.authorization_id=a.id),a.amount))
      AND ROUND(NEW.amount+COALESCE((SELECT SUM(x.amount) FROM owner_loss_compensation_applications x WHERE x.settlement_id=s.id),0)-
        COALESCE((SELECT SUM(CAST(j.value AS NUMERIC)) FROM owner_recovery_adjustments d,json_each(d.reversals) j JOIN owner_loss_compensation_applications x ON CAST(x.id AS TEXT)=j.key WHERE x.settlement_id=s.id),0),2)
        <=CAST(json_extract(s.snapshot,'$.totals.payout_due') AS NUMERIC)
    ) BEGIN SELECT RAISE(ABORT,'invalid_compensation_application'); END""",
}
for action in ('UPDATE', 'DELETE'):
    name = 'recovery_adjustment_no_' + action.lower()
    TRIGGERS[name] = f"CREATE TRIGGER {name} BEFORE {action} ON owner_recovery_adjustments BEGIN SELECT RAISE(ABORT,'immutable_recovery_adjustment'); END"


def upgrade():
    for sql in DDL:
        op.execute(sql)
    op.execute('DROP TRIGGER IF EXISTS loss_comp_application_limit')
    for sql in TRIGGERS.values():
        op.execute(sql)


def downgrade():
    if op.get_bind().execute(sa.text('SELECT COUNT(*) FROM owner_recovery_adjustments')).scalar():
        raise RuntimeError('Recovery decisions exist: destructive downgrade refused')
    for name in TRIGGERS:
        op.execute('DROP TRIGGER ' + name)
    op.drop_table('owner_recovery_adjustments')
    op.execute(PREVIOUS_APPLICATION_TRIGGER)

PREVIOUS_APPLICATION_TRIGGER = """CREATE TRIGGER loss_comp_application_limit BEFORE INSERT ON owner_loss_compensation_applications WHEN NOT EXISTS (
 SELECT 1 FROM owner_loss_compensation_authorizations a JOIN owner_settlements s ON s.id=NEW.settlement_id
 WHERE a.id=NEW.authorization_id AND a.owner_id=NEW.owner_id AND s.owner_id=NEW.owner_id AND s.status='closed'
 AND EXISTS(SELECT 1 FROM json_each(a.settlement_ids) j WHERE j.value=NEW.settlement_id)
 AND ROUND(NEW.amount+COALESCE((SELECT SUM(p.amount) FROM owner_loss_compensation_applications p WHERE p.authorization_id=a.id),0),2)<=a.amount
 AND ROUND(NEW.amount+COALESCE((SELECT SUM(p.amount) FROM owner_loss_compensation_applications p WHERE p.settlement_id=s.id),0),2)<=CAST(json_extract(s.snapshot,'$.totals.payout_due') AS NUMERIC)
 ) BEGIN SELECT RAISE(ABORT,'invalid_compensation_application'); END"""
