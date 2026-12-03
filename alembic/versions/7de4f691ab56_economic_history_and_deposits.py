"""A-01/A-02/M-01: economic history, deposit decisions and expense request identity.
Historical repair authorized 2026-12-02: shared schema 70a1b2c3d4e5 precedes this revision. No historical corrections or fiscal branch.
"""
from alembic import op
import sqlalchemy as sa
revision='7de4f691ab56'
down_revision='70a1b2c3d4e5'
branch_labels=None
depends_on=None

DDL = ['\n'
 'CREATE TABLE booking_economic_operations (\n'
 '\tid INTEGER NOT NULL, \n'
 '\tbooking_id INTEGER NOT NULL, \n'
 '\tkind VARCHAR(24) NOT NULL, \n'
 '\tamount NUMERIC(12, 2) NOT NULL, \n'
 '\teffective_date DATE NOT NULL, \n'
 '\treason TEXT NOT NULL, \n'
 '\tevidence TEXT NOT NULL, \n'
 '\tsource_allocation_id INTEGER, \n'
 '\tparent_id INTEGER, \n'
 '\ttarget_charge_id INTEGER, \n'
 '\ttarget_allocation_id INTEGER, \n'
 '\tpayment_id INTEGER, \n'
 '\trequest_key VARCHAR(36) NOT NULL, \n'
 '\tfingerprint VARCHAR(64) NOT NULL, \n'
 '\treviewed_state VARCHAR(64) NOT NULL, \n'
 '\tsnapshot JSON NOT NULL, \n'
 '\tcreated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, \n'
 '\tPRIMARY KEY (id), \n'
 "\tCHECK (kind IN ('extraordinary','apply') OR target_charge_id IS NULL), \n"
 "\tCHECK (kind IN ('refund','cancel_refund','release_retention','apply') OR parent_id IS NULL), \n"
 '\tCHECK (kind IN '
 "('extraordinary','authorize_refund','cancel_refund','refund','retain','release_retention','apply')), \n"
 '\tCHECK (amount > 0), \n'
 '\tCHECK (length(trim(reason)) > 0 AND length(trim(evidence)) > 0), \n'
 "\tCHECK ((kind='extraordinary' AND source_allocation_id IS NULL AND target_charge_id IS NOT NULL) OR "
 "(kind!='extraordinary' AND source_allocation_id IS NOT NULL)), \n"
 "\tCHECK ((kind IN ('refund','cancel_refund','release_retention') AND parent_id IS NOT NULL) OR kind NOT IN "
 "('refund','cancel_refund','release_retention')), \n"
 "\tCHECK ((kind='refund' AND payment_id IS NOT NULL) OR (kind!='refund' AND payment_id IS NULL)), \n"
 "\tCHECK ((kind='apply' AND target_charge_id IS NOT NULL AND target_allocation_id IS NOT NULL) OR "
 "(kind!='apply' AND target_allocation_id IS NULL)), \n"
 '\tFOREIGN KEY(booking_id) REFERENCES bookings (id) ON DELETE RESTRICT, \n'
 '\tFOREIGN KEY(source_allocation_id) REFERENCES payment_allocations (id) ON DELETE RESTRICT, \n'
 '\tFOREIGN KEY(parent_id) REFERENCES booking_economic_operations (id) ON DELETE RESTRICT, \n'
 '\tFOREIGN KEY(target_charge_id) REFERENCES booking_charges (id) ON DELETE RESTRICT, \n'
 '\tFOREIGN KEY(target_allocation_id) REFERENCES payment_allocations (id) ON DELETE RESTRICT DEFERRABLE '
 'INITIALLY DEFERRED, \n'
 '\tUNIQUE (payment_id), \n'
 '\tFOREIGN KEY(payment_id) REFERENCES payments (id) ON DELETE RESTRICT, \n'
 '\tUNIQUE (request_key)\n'
 ')\n'
 '\n',
 'CREATE UNIQUE INDEX uq_extraordinary_operation_charge ON booking_economic_operations (target_charge_id) '
 "WHERE kind='extraordinary'",
 'CREATE INDEX ix_booking_economic_operations_source_allocation_id ON booking_economic_operations '
 '(source_allocation_id)',
 'CREATE INDEX ix_booking_economic_operations_booking_id ON booking_economic_operations (booking_id)']
SQL = ['CREATE TRIGGER IF NOT EXISTS a01_booking_charges_update BEFORE UPDATE ON booking_charges WHEN '
 "(OLD.lifecycle!='draft') AND NOT (OLD.lifecycle='posted' AND NEW.lifecycle='void' AND NEW.voided_at IS NOT "
 'NULL AND length(trim(NEW.reason))>0 AND NEW.id IS OLD.id AND NEW.booking_id IS OLD.booking_id AND '
 'NEW.financial_terms_id IS OLD.financial_terms_id AND NEW.type IS OLD.type AND NEW.direction IS '
 'OLD.direction AND NEW.concept IS OLD.concept AND NEW.service_period_start IS OLD.service_period_start AND '
 'NEW.service_period_end IS OLD.service_period_end AND NEW.due_date IS OLD.due_date AND NEW.amount IS '
 'OLD.amount AND NEW.currency IS OLD.currency AND NEW.generation_key IS OLD.generation_key AND '
 'NEW.corrects_charge_id IS OLD.corrects_charge_id AND NEW.created_at IS OLD.created_at AND NEW.posted_at IS '
 'OLD.posted_at AND NOT EXISTS(SELECT 1 FROM payment_allocations WHERE charge_id=OLD.id) AND NOT '
 'EXISTS(SELECT 1 FROM sepa_debit_charge_allocations a JOIN sepa_debits d ON d.id=a.debit_id JOIN '
 'sepa_batch_groups g ON g.id=d.group_id JOIN sepa_batches b ON b.id=g.batch_id WHERE a.charge_id=OLD.id AND '
 "a.reserved=1 AND b.status!='prepared')) BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_booking_charges_delete BEFORE DELETE ON booking_charges WHEN '
 "OLD.lifecycle!='draft' BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 "CREATE TRIGGER IF NOT EXISTS a01_payments_update BEFORE UPDATE ON payments WHEN (OLD.lifecycle!='draft') "
 "AND NOT (OLD.lifecycle='posted' AND NEW.lifecycle='void' AND NEW.voided_at IS NOT NULL AND NEW.id IS "
 'OLD.id AND NEW.booking_id IS OLD.booking_id AND NEW.effective_date IS OLD.effective_date AND NEW.amount IS '
 'OLD.amount AND NEW.currency IS OLD.currency AND NEW.direction IS OLD.direction AND NEW.method IS '
 'OLD.method AND NEW.external_reference IS OLD.external_reference AND NEW.corrects_payment_id IS '
 'OLD.corrects_payment_id AND NEW.notes IS OLD.notes AND NEW.created_at IS OLD.created_at AND NEW.posted_at '
 'IS OLD.posted_at AND EXISTS(SELECT 1 FROM payment_correction_operations o WHERE '
 'o.original_payment_id=OLD.id AND o.before_amount=OLD.amount) AND NOT EXISTS(SELECT 1 FROM '
 'owner_settlement_lines l JOIN payment_allocations a ON a.id=l.payment_allocation_id WHERE '
 "a.payment_id=OLD.id)) BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 "CREATE TRIGGER IF NOT EXISTS a01_payments_delete BEFORE DELETE ON payments WHEN OLD.lifecycle!='draft' "
 "BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_payment_registrations_update BEFORE UPDATE ON payment_registrations WHEN '
 "(1) BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_payment_registrations_delete BEFORE DELETE ON payment_registrations WHEN '
 "1 BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_booking_financial_terms_update BEFORE UPDATE ON booking_financial_terms '
 "WHEN (OLD.status!='draft') AND NOT (OLD.status='confirmed' AND NEW.status='superseded' AND "
 'NEW.effective_until>OLD.effective_from AND NEW.id IS OLD.id AND NEW.booking_id IS OLD.booking_id AND '
 'NEW.version IS OLD.version AND NEW.effective_from IS OLD.effective_from AND NEW.monthly_rent IS '
 'OLD.monthly_rent AND NEW.currency IS OLD.currency AND NEW.usual_due_day IS OLD.usual_due_day AND '
 'NEW.deposit_agreed IS OLD.deposit_agreed AND NEW.created_at IS OLD.created_at AND NEW.confirmed_at IS '
 'OLD.confirmed_at AND NEW.supersedes_id IS OLD.supersedes_id AND NEW.notes IS OLD.notes AND EXISTS(SELECT 1 '
 'FROM booking_financial_terms successor WHERE successor.supersedes_id=OLD.id AND '
 "successor.booking_id=OLD.booking_id AND successor.status='confirmed' AND "
 'successor.effective_from=NEW.effective_until) AND NOT EXISTS(SELECT 1 FROM booking_charges c WHERE '
 "c.financial_terms_id=OLD.id AND c.lifecycle='posted' AND c.service_period_end>NEW.effective_until)) BEGIN "
 "SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_booking_financial_terms_delete BEFORE DELETE ON booking_financial_terms '
 "WHEN OLD.status!='draft' BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_payment_correction_validate BEFORE INSERT ON '
 'payment_correction_operations BEGIN \n'
 ' SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM payments p WHERE p.id=NEW.original_payment_id AND '
 "p.lifecycle='posted' AND p.direction='receipt' AND p.method!='sepa_direct_debit' AND "
 'p.amount=NEW.before_amount)\n'
 ' OR EXISTS(SELECT 1 FROM owner_settlement_lines l JOIN payment_allocations a ON '
 'a.id=l.payment_allocation_id WHERE a.payment_id=NEW.original_payment_id)\n'
 ' OR EXISTS(SELECT 1 FROM payments p WHERE p.corrects_payment_id=NEW.original_payment_id AND p.id IS NOT '
 "NEW.replacement_payment_id AND p.lifecycle!='void')\n"
 ' OR EXISTS(SELECT 1 FROM booking_economic_operations o JOIN payment_allocations a ON '
 'a.id=o.source_allocation_id WHERE a.payment_id=NEW.original_payment_id)\n'
 " OR (NEW.kind='replace' AND NOT EXISTS(SELECT 1 FROM payments r JOIN payments p ON "
 'p.id=NEW.original_payment_id WHERE r.id=NEW.replacement_payment_id AND r.booking_id=p.booking_id AND '
 "r.amount=NEW.after_amount AND r.corrects_payment_id=p.id AND r.lifecycle='posted' AND "
 "r.direction='receipt' AND r.currency=p.currency))\n"
 " THEN RAISE(ABORT,'invalid_payment_correction') END;\n"
 ' END',
 'CREATE TRIGGER IF NOT EXISTS a01_payment_correction_apply AFTER INSERT ON payment_correction_operations '
 "BEGIN UPDATE payments SET lifecycle='void',voided_at=strftime('%Y-%m-%d %H:%M:%f','now') WHERE "
 'id=NEW.original_payment_id; END',
 'CREATE TRIGGER IF NOT EXISTS a01_payment_allocations_update BEFORE UPDATE ON payment_allocations WHEN (1) '
 'AND NOT (NEW.id IS OLD.id AND NEW.payment_id IS OLD.payment_id AND NEW.charge_id IS OLD.charge_id AND '
 'NEW.created_at IS OLD.created_at AND NEW.amount>OLD.amount AND NOT EXISTS(SELECT 1 FROM '
 'owner_settlement_lines WHERE payment_allocation_id=OLD.id) AND (EXISTS(SELECT 1 FROM '
 'payment_allocation_operations o, json_each(o.changes) j WHERE o.payment_id=OLD.payment_id AND '
 'o.rowid=(SELECT MAX(rowid) FROM payment_allocation_operations WHERE payment_id=OLD.payment_id) AND '
 "CAST(json_extract(j.value,'$.allocation_id') AS INTEGER)=OLD.id AND CAST(json_extract(j.value,'$.before') "
 "AS NUMERIC)=OLD.amount AND CAST(json_extract(j.value,'$.after') AS NUMERIC)=NEW.amount) OR EXISTS(SELECT 1 "
 "FROM booking_economic_operations o WHERE o.kind='apply' AND o.target_allocation_id=OLD.id AND o.id=(SELECT "
 'MAX(id) FROM booking_economic_operations WHERE target_allocation_id=OLD.id) AND '
 "CAST(json_extract(o.snapshot,'$.target_before') AS NUMERIC)=OLD.amount AND "
 "ROUND(OLD.amount+o.amount,2)=NEW.amount))) BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_payment_allocations_delete BEFORE DELETE ON payment_allocations WHEN 1 '
 "BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_assignment_validate BEFORE INSERT ON payment_allocation_operations '
 'BEGIN \n'
 ' SELECT CASE WHEN EXISTS(SELECT 1 FROM owner_settlement_lines l JOIN payment_allocations a ON '
 'a.id=l.payment_allocation_id WHERE a.payment_id=NEW.payment_id) OR EXISTS(SELECT 1 FROM '
 'booking_economic_operations o JOIN payment_allocations a ON a.id=o.source_allocation_id WHERE '
 'a.payment_id=NEW.payment_id) OR NOT EXISTS(SELECT 1 FROM payments WHERE id=NEW.payment_id AND '
 "lifecycle='posted' AND direction='receipt') OR EXISTS(SELECT 1 FROM json_each(NEW.changes) j LEFT JOIN "
 "payment_allocations a ON a.id=CAST(json_extract(j.value,'$.allocation_id') AS INTEGER) WHERE (a.id IS NOT "
 "NULL AND (a.payment_id!=NEW.payment_id OR a.charge_id!=CAST(json_extract(j.value,'$.charge_id') AS "
 "INTEGER) OR a.amount!=CAST(json_extract(j.value,'$.before') AS NUMERIC))) OR (a.id IS NULL AND "
 "CAST(json_extract(j.value,'$.before') AS NUMERIC)!=0) OR CAST(json_extract(j.value,'$.added') AS "
 "NUMERIC)<=0 OR ROUND(CAST(json_extract(j.value,'$.before') AS "
 "NUMERIC)+CAST(json_extract(j.value,'$.added') AS NUMERIC),2)!=CAST(json_extract(j.value,'$.after') AS "
 "NUMERIC)) THEN RAISE(ABORT,'invalid_assignment_audit') END;\n"
 ' END',
 'CREATE TRIGGER IF NOT EXISTS a01_assignment_apply AFTER INSERT ON payment_allocation_operations BEGIN '
 "UPDATE payment_allocations SET amount=(SELECT CAST(json_extract(j.value,'$.after') AS NUMERIC) FROM "
 "json_each(NEW.changes) j WHERE CAST(json_extract(j.value,'$.allocation_id') AS "
 'INTEGER)=payment_allocations.id) WHERE payment_id=NEW.payment_id AND id IN (SELECT '
 "CAST(json_extract(value,'$.allocation_id') AS INTEGER) FROM json_each(NEW.changes)); INSERT INTO "
 "payment_allocations(id,payment_id,charge_id,amount) SELECT CAST(json_extract(j.value,'$.allocation_id') AS "
 "INTEGER), NEW.payment_id, CAST(json_extract(j.value,'$.charge_id') AS INTEGER), "
 "CAST(json_extract(j.value,'$.after') AS NUMERIC) FROM json_each(NEW.changes) j WHERE NOT EXISTS(SELECT 1 "
 "FROM payment_allocations a WHERE a.id=CAST(json_extract(j.value,'$.allocation_id') AS INTEGER)); END",
 'CREATE TRIGGER IF NOT EXISTS a01_allocation_bounds_insert BEFORE INSERT ON payment_allocations BEGIN \n'
 ' SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM payments p JOIN booking_charges c ON c.id=NEW.charge_id WHERE '
 "p.id=NEW.payment_id AND p.lifecycle='posted' AND c.lifecycle='posted' AND p.booking_id=c.booking_id AND "
 "p.currency=c.currency AND c.direction='debit') THEN RAISE(ABORT,'invalid_allocation_parent') END;\n"
 ' SELECT CASE WHEN ROUND(NEW.amount+COALESCE((SELECT SUM(amount) FROM payment_allocations WHERE '
 'payment_id=NEW.payment_id ),0)-COALESCE((SELECT SUM(o.amount) FROM booking_economic_operations o JOIN '
 "payment_allocations a ON a.id=o.source_allocation_id WHERE o.kind='apply' AND "
 'a.payment_id=NEW.payment_id),0),2)>(SELECT amount FROM payments WHERE id=NEW.payment_id) THEN '
 "RAISE(ABORT,'payment_overallocated') END;\n"
 '  END',
 'CREATE TRIGGER IF NOT EXISTS a01_allocation_bounds_update BEFORE UPDATE ON payment_allocations BEGIN \n'
 ' SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM payments p JOIN booking_charges c ON c.id=NEW.charge_id WHERE '
 "p.id=NEW.payment_id AND p.lifecycle='posted' AND c.lifecycle='posted' AND p.booking_id=c.booking_id AND "
 "p.currency=c.currency AND c.direction='debit') THEN RAISE(ABORT,'invalid_allocation_parent') END;\n"
 ' SELECT CASE WHEN ROUND(NEW.amount+COALESCE((SELECT SUM(amount) FROM payment_allocations WHERE '
 'payment_id=NEW.payment_id AND id!=OLD.id),0)-COALESCE((SELECT SUM(o.amount) FROM '
 'booking_economic_operations o JOIN payment_allocations a ON a.id=o.source_allocation_id WHERE '
 "o.kind='apply' AND a.payment_id=NEW.payment_id),0),2)>(SELECT amount FROM payments WHERE "
 "id=NEW.payment_id) THEN RAISE(ABORT,'payment_overallocated') END;\n"
 '  END',
 'CREATE TRIGGER IF NOT EXISTS a01_expenses_update BEFORE UPDATE ON expenses WHEN (1) AND NOT '
 "(OLD.lifecycle='posted' AND NEW.id IS OLD.id AND NEW.property_id IS OLD.property_id AND NEW.owner_id IS "
 'OLD.owner_id AND NEW.expense_date IS OLD.expense_date AND NEW.supplier IS OLD.supplier AND NEW.vat_rate IS '
 'OLD.vat_rate AND NEW.withholding_rate IS OLD.withholding_rate AND NEW.borne_by IS OLD.borne_by AND '
 'NEW.notes IS OLD.notes AND NEW.created_at IS OLD.created_at AND NEW.provider_id IS OLD.provider_id AND '
 'NEW.provider_snapshot IS OLD.provider_snapshot AND NEW.request_key IS OLD.request_key AND NEW.fingerprint '
 'IS OLD.fingerprint AND EXISTS(SELECT 1 FROM expense_correction_operations o WHERE o.expense_id=OLD.id AND '
 'o.rowid=(SELECT MAX(rowid) FROM expense_correction_operations WHERE expense_id=OLD.id) AND OLD.id IS '
 "CAST(json_extract(o.before_state,'$.id') AS NUMERIC) AND OLD.property_id IS "
 "CAST(json_extract(o.before_state,'$.property_id') AS NUMERIC) AND OLD.owner_id IS "
 "CAST(json_extract(o.before_state,'$.owner_id') AS NUMERIC) AND OLD.category_id IS "
 "CAST(json_extract(o.before_state,'$.category_id') AS NUMERIC) AND OLD.expense_date IS "
 "json_extract(o.before_state,'$.expense_date') AND OLD.concept IS json_extract(o.before_state,'$.concept') "
 "AND OLD.supplier IS json_extract(o.before_state,'$.supplier') AND OLD.base_amount IS "
 "CAST(json_extract(o.before_state,'$.base_amount') AS NUMERIC) AND OLD.vat_rate IS "
 "CAST(json_extract(o.before_state,'$.vat_rate') AS NUMERIC) AND OLD.vat_amount IS "
 "CAST(json_extract(o.before_state,'$.vat_amount') AS NUMERIC) AND OLD.withholding_rate IS "
 "CAST(json_extract(o.before_state,'$.withholding_rate') AS NUMERIC) AND OLD.withholding_amount IS "
 "CAST(json_extract(o.before_state,'$.withholding_amount') AS NUMERIC) AND OLD.total_amount IS "
 "CAST(json_extract(o.before_state,'$.total_amount') AS NUMERIC) AND OLD.borne_by IS "
 "json_extract(o.before_state,'$.borne_by') AND OLD.lifecycle IS json_extract(o.before_state,'$.lifecycle') "
 "AND OLD.notes IS json_extract(o.before_state,'$.notes') AND OLD.provider_id IS "
 "CAST(json_extract(o.before_state,'$.provider_id') AS NUMERIC) AND json(OLD.provider_snapshot) IS "
 "json(json_extract(o.before_state,'$.provider_snapshot')) AND OLD.voided_at IS "
 "json_extract(o.before_state,'$.voided_at') AND OLD.request_key IS "
 "json_extract(o.before_state,'$.request_key') AND OLD.fingerprint IS "
 "json_extract(o.before_state,'$.fingerprint') AND NEW.id IS CAST(json_extract(o.after_state,'$.id') AS "
 "NUMERIC) AND NEW.property_id IS CAST(json_extract(o.after_state,'$.property_id') AS NUMERIC) AND "
 "NEW.owner_id IS CAST(json_extract(o.after_state,'$.owner_id') AS NUMERIC) AND NEW.category_id IS "
 "CAST(json_extract(o.after_state,'$.category_id') AS NUMERIC) AND NEW.expense_date IS "
 "json_extract(o.after_state,'$.expense_date') AND NEW.concept IS json_extract(o.after_state,'$.concept') "
 "AND NEW.supplier IS json_extract(o.after_state,'$.supplier') AND NEW.base_amount IS "
 "CAST(json_extract(o.after_state,'$.base_amount') AS NUMERIC) AND NEW.vat_rate IS "
 "CAST(json_extract(o.after_state,'$.vat_rate') AS NUMERIC) AND NEW.vat_amount IS "
 "CAST(json_extract(o.after_state,'$.vat_amount') AS NUMERIC) AND NEW.withholding_rate IS "
 "CAST(json_extract(o.after_state,'$.withholding_rate') AS NUMERIC) AND NEW.withholding_amount IS "
 "CAST(json_extract(o.after_state,'$.withholding_amount') AS NUMERIC) AND NEW.total_amount IS "
 "CAST(json_extract(o.after_state,'$.total_amount') AS NUMERIC) AND NEW.borne_by IS "
 "json_extract(o.after_state,'$.borne_by') AND NEW.lifecycle IS json_extract(o.after_state,'$.lifecycle') "
 "AND NEW.notes IS json_extract(o.after_state,'$.notes') AND NEW.provider_id IS "
 "CAST(json_extract(o.after_state,'$.provider_id') AS NUMERIC) AND json(NEW.provider_snapshot) IS "
 "json(json_extract(o.after_state,'$.provider_snapshot')) AND NEW.voided_at IS "
 "json_extract(o.after_state,'$.voided_at') AND NEW.request_key IS "
 "json_extract(o.after_state,'$.request_key') AND NEW.fingerprint IS "
 "json_extract(o.after_state,'$.fingerprint')) AND NOT EXISTS(SELECT 1 FROM owner_settlement_lines l JOIN "
 'expense_payments p ON p.id=l.expense_payment_id WHERE p.expense_id=OLD.id)) BEGIN SELECT '
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_expenses_delete BEFORE DELETE ON expenses WHEN 1 BEGIN SELECT '
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_expense_correction_operations_validate BEFORE INSERT ON '
 'expense_correction_operations BEGIN SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM expenses e WHERE '
 "e.id=NEW.expense_id AND e.lifecycle='posted' AND e.id IS CAST(json_extract(NEW.before_state,'$.id') AS "
 "NUMERIC) AND e.property_id IS CAST(json_extract(NEW.before_state,'$.property_id') AS NUMERIC) AND "
 "e.owner_id IS CAST(json_extract(NEW.before_state,'$.owner_id') AS NUMERIC) AND e.category_id IS "
 "CAST(json_extract(NEW.before_state,'$.category_id') AS NUMERIC) AND e.expense_date IS "
 "json_extract(NEW.before_state,'$.expense_date') AND e.concept IS "
 "json_extract(NEW.before_state,'$.concept') AND e.supplier IS json_extract(NEW.before_state,'$.supplier') "
 "AND e.base_amount IS CAST(json_extract(NEW.before_state,'$.base_amount') AS NUMERIC) AND e.vat_rate IS "
 "CAST(json_extract(NEW.before_state,'$.vat_rate') AS NUMERIC) AND e.vat_amount IS "
 "CAST(json_extract(NEW.before_state,'$.vat_amount') AS NUMERIC) AND e.withholding_rate IS "
 "CAST(json_extract(NEW.before_state,'$.withholding_rate') AS NUMERIC) AND e.withholding_amount IS "
 "CAST(json_extract(NEW.before_state,'$.withholding_amount') AS NUMERIC) AND e.total_amount IS "
 "CAST(json_extract(NEW.before_state,'$.total_amount') AS NUMERIC) AND e.borne_by IS "
 "json_extract(NEW.before_state,'$.borne_by') AND e.lifecycle IS "
 "json_extract(NEW.before_state,'$.lifecycle') AND e.notes IS json_extract(NEW.before_state,'$.notes') AND "
 "e.provider_id IS CAST(json_extract(NEW.before_state,'$.provider_id') AS NUMERIC) AND "
 "json(e.provider_snapshot) IS json(json_extract(NEW.before_state,'$.provider_snapshot')) AND e.voided_at IS "
 "json_extract(NEW.before_state,'$.voided_at') AND e.request_key IS "
 "json_extract(NEW.before_state,'$.request_key') AND e.fingerprint IS "
 "json_extract(NEW.before_state,'$.fingerprint')) OR EXISTS(SELECT 1 FROM owner_settlement_lines l JOIN "
 'expense_payments p ON p.id=l.expense_payment_id WHERE p.expense_id=NEW.expense_id) THEN '
 "RAISE(ABORT,'stale_or_consumed_expense_audit') END; END",
 'CREATE TRIGGER IF NOT EXISTS a01_expense_correction_operations_apply AFTER INSERT ON '
 'expense_correction_operations BEGIN UPDATE expenses SET '
 "base_amount=CAST(json_extract(NEW.after_state,'$.base_amount') AS NUMERIC), "
 "vat_amount=CAST(json_extract(NEW.after_state,'$.vat_amount') AS NUMERIC), "
 "withholding_amount=CAST(json_extract(NEW.after_state,'$.withholding_amount') AS NUMERIC), "
 "total_amount=CAST(json_extract(NEW.after_state,'$.total_amount') AS NUMERIC), "
 "concept=json_extract(NEW.after_state,'$.concept'), "
 "category_id=CAST(json_extract(NEW.after_state,'$.category_id') AS NUMERIC), "
 "lifecycle=json_extract(NEW.after_state,'$.lifecycle'), "
 "voided_at=json_extract(NEW.after_state,'$.voided_at') WHERE id=NEW.expense_id; END",
 'CREATE TRIGGER IF NOT EXISTS a01_expense_payments_update BEFORE UPDATE ON expense_payments WHEN (1) AND '
 "NOT (OLD.lifecycle='posted' AND NEW.id IS OLD.id AND NEW.expense_id IS OLD.expense_id AND "
 'NEW.effective_date IS OLD.effective_date AND NEW.amount IS OLD.amount AND NEW.direction IS OLD.direction '
 'AND NEW.paid_by IS OLD.paid_by AND NEW.paid_by_owner_id IS OLD.paid_by_owner_id AND NEW.method IS '
 'OLD.method AND NEW.reference IS OLD.reference AND NEW.notes IS OLD.notes AND NEW.corrects_id IS '
 'OLD.corrects_id AND NEW.request_key IS OLD.request_key AND NEW.fingerprint IS OLD.fingerprint AND '
 'NEW.created_at IS OLD.created_at AND EXISTS(SELECT 1 FROM expense_payment_void_operations o WHERE '
 'o.payment_id=OLD.id AND o.rowid=(SELECT MAX(rowid) FROM expense_payment_void_operations WHERE '
 "payment_id=OLD.id) AND OLD.id IS CAST(json_extract(o.before_state,'$.id') AS NUMERIC) AND OLD.expense_id "
 "IS CAST(json_extract(o.before_state,'$.expense_id') AS NUMERIC) AND OLD.effective_date IS "
 "json_extract(o.before_state,'$.effective_date') AND OLD.amount IS "
 "CAST(json_extract(o.before_state,'$.amount') AS NUMERIC) AND OLD.direction IS "
 "json_extract(o.before_state,'$.direction') AND OLD.paid_by IS json_extract(o.before_state,'$.paid_by') AND "
 "OLD.paid_by_owner_id IS CAST(json_extract(o.before_state,'$.paid_by_owner_id') AS NUMERIC) AND OLD.method "
 "IS json_extract(o.before_state,'$.method') AND OLD.reference IS json_extract(o.before_state,'$.reference') "
 "AND OLD.notes IS json_extract(o.before_state,'$.notes') AND OLD.corrects_id IS "
 "CAST(json_extract(o.before_state,'$.corrects_id') AS NUMERIC) AND OLD.request_key IS "
 "json_extract(o.before_state,'$.request_key') AND OLD.fingerprint IS "
 "json_extract(o.before_state,'$.fingerprint') AND OLD.lifecycle IS "
 "json_extract(o.before_state,'$.lifecycle') AND OLD.voided_at IS json_extract(o.before_state,'$.voided_at') "
 "AND NEW.id IS CAST(json_extract(o.after_state,'$.id') AS NUMERIC) AND NEW.expense_id IS "
 "CAST(json_extract(o.after_state,'$.expense_id') AS NUMERIC) AND NEW.effective_date IS "
 "json_extract(o.after_state,'$.effective_date') AND NEW.amount IS "
 "CAST(json_extract(o.after_state,'$.amount') AS NUMERIC) AND NEW.direction IS "
 "json_extract(o.after_state,'$.direction') AND NEW.paid_by IS json_extract(o.after_state,'$.paid_by') AND "
 "NEW.paid_by_owner_id IS CAST(json_extract(o.after_state,'$.paid_by_owner_id') AS NUMERIC) AND NEW.method "
 "IS json_extract(o.after_state,'$.method') AND NEW.reference IS json_extract(o.after_state,'$.reference') "
 "AND NEW.notes IS json_extract(o.after_state,'$.notes') AND NEW.corrects_id IS "
 "CAST(json_extract(o.after_state,'$.corrects_id') AS NUMERIC) AND NEW.request_key IS "
 "json_extract(o.after_state,'$.request_key') AND NEW.fingerprint IS "
 "json_extract(o.after_state,'$.fingerprint') AND NEW.lifecycle IS json_extract(o.after_state,'$.lifecycle') "
 "AND NEW.voided_at IS json_extract(o.after_state,'$.voided_at')) AND NOT EXISTS(SELECT 1 FROM "
 'owner_settlement_lines l JOIN expense_payments p ON p.id=l.expense_payment_id WHERE '
 "p.expense_id=OLD.expense_id)) BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_expense_payments_delete BEFORE DELETE ON expense_payments WHEN 1 BEGIN '
 "SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_expense_payment_void_operations_validate BEFORE INSERT ON '
 'expense_payment_void_operations BEGIN SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM expense_payments e WHERE '
 "e.id=NEW.payment_id AND e.lifecycle='posted' AND e.id IS CAST(json_extract(NEW.before_state,'$.id') AS "
 "NUMERIC) AND e.expense_id IS CAST(json_extract(NEW.before_state,'$.expense_id') AS NUMERIC) AND "
 "e.effective_date IS json_extract(NEW.before_state,'$.effective_date') AND e.amount IS "
 "CAST(json_extract(NEW.before_state,'$.amount') AS NUMERIC) AND e.direction IS "
 "json_extract(NEW.before_state,'$.direction') AND e.paid_by IS json_extract(NEW.before_state,'$.paid_by') "
 "AND e.paid_by_owner_id IS CAST(json_extract(NEW.before_state,'$.paid_by_owner_id') AS NUMERIC) AND "
 "e.method IS json_extract(NEW.before_state,'$.method') AND e.reference IS "
 "json_extract(NEW.before_state,'$.reference') AND e.notes IS json_extract(NEW.before_state,'$.notes') AND "
 "e.corrects_id IS CAST(json_extract(NEW.before_state,'$.corrects_id') AS NUMERIC) AND e.request_key IS "
 "json_extract(NEW.before_state,'$.request_key') AND e.fingerprint IS "
 "json_extract(NEW.before_state,'$.fingerprint') AND e.lifecycle IS "
 "json_extract(NEW.before_state,'$.lifecycle') AND e.voided_at IS "
 "json_extract(NEW.before_state,'$.voided_at')) OR EXISTS(SELECT 1 FROM owner_settlement_lines l JOIN "
 'expense_payments p ON p.id=l.expense_payment_id WHERE p.expense_id=NEW.expense_id) THEN '
 "RAISE(ABORT,'stale_or_consumed_expense_audit') END; END",
 'CREATE TRIGGER IF NOT EXISTS a01_expense_payment_void_operations_apply AFTER INSERT ON '
 'expense_payment_void_operations BEGIN UPDATE expense_payments SET '
 "lifecycle=json_extract(NEW.after_state,'$.lifecycle'), "
 "voided_at=json_extract(NEW.after_state,'$.voided_at') WHERE id=NEW.payment_id; END",
 'CREATE TRIGGER IF NOT EXISTS a01_expense_revision_limits BEFORE INSERT ON expense_correction_operations '
 'BEGIN \n'
 " SELECT CASE WHEN (NEW.kind='void' AND (json_extract(NEW.after_state,'$.lifecycle')!='void' OR "
 "EXISTS(SELECT 1 FROM expense_payments WHERE expense_id=NEW.expense_id AND lifecycle='posted')))\n"
 " OR (NEW.kind='correct' AND (json_extract(NEW.after_state,'$.lifecycle')!='posted' OR "
 "CAST(json_extract(NEW.after_state,'$.total_amount') AS NUMERIC)<COALESCE((SELECT SUM(amount) FROM "
 "expense_payments WHERE expense_id=NEW.expense_id AND lifecycle='posted'),0)))\n"
 " OR EXISTS(SELECT 1 FROM expense_payments WHERE expense_id=NEW.expense_id AND direction='reversal')\n"
 " OR ROUND(CAST(json_extract(NEW.after_state,'$.base_amount') AS "
 "NUMERIC)*CAST(json_extract(NEW.after_state,'$.vat_rate') AS "
 "NUMERIC)/100,2)!=CAST(json_extract(NEW.after_state,'$.vat_amount') AS NUMERIC)\n"
 " OR ROUND(CAST(json_extract(NEW.after_state,'$.base_amount') AS "
 "NUMERIC)*CAST(json_extract(NEW.after_state,'$.withholding_rate') AS "
 "NUMERIC)/100,2)!=CAST(json_extract(NEW.after_state,'$.withholding_amount') AS NUMERIC)\n"
 " OR ROUND(CAST(json_extract(NEW.after_state,'$.base_amount') AS "
 "NUMERIC)+CAST(json_extract(NEW.after_state,'$.vat_amount') AS "
 "NUMERIC)-CAST(json_extract(NEW.after_state,'$.withholding_amount') AS "
 "NUMERIC),2)!=CAST(json_extract(NEW.after_state,'$.total_amount') AS NUMERIC)\n"
 " THEN RAISE(ABORT,'invalid_expense_revision') END;\n"
 ' END',
 'CREATE TRIGGER IF NOT EXISTS a01_expense_void_limits BEFORE INSERT ON expense_payment_void_operations '
 "BEGIN SELECT CASE WHEN NEW.no_money_moved!=1 OR json_extract(NEW.after_state,'$.lifecycle')!='void' OR "
 'EXISTS(SELECT 1 FROM expense_payments WHERE corrects_id=NEW.payment_id) OR NOT EXISTS(SELECT 1 FROM '
 "expense_payments WHERE id=NEW.payment_id AND expense_id=NEW.expense_id AND direction='payment') THEN "
 "RAISE(ABORT,'invalid_payment_void') END; END",
 'CREATE TRIGGER IF NOT EXISTS a01_custody_update BEFORE UPDATE ON payment_custody WHEN EXISTS(SELECT 1 FROM '
 'owner_settlement_lines l JOIN payment_allocations a ON a.id=l.payment_allocation_id WHERE '
 'a.payment_id=OLD.payment_id) OR EXISTS(SELECT 1 FROM payment_correction_operations WHERE '
 'original_payment_id=OLD.payment_id) OR EXISTS(SELECT 1 FROM booking_economic_operations o JOIN '
 'payment_allocations a ON a.id=o.source_allocation_id WHERE a.payment_id=OLD.payment_id) BEGIN SELECT '
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_custody_delete BEFORE DELETE ON payment_custody WHEN EXISTS(SELECT 1 FROM '
 'owner_settlement_lines l JOIN payment_allocations a ON a.id=l.payment_allocation_id WHERE '
 'a.payment_id=OLD.payment_id) OR EXISTS(SELECT 1 FROM payment_correction_operations WHERE '
 'original_payment_id=OLD.payment_id) OR EXISTS(SELECT 1 FROM booking_economic_operations o JOIN '
 'payment_allocations a ON a.id=o.source_allocation_id WHERE a.payment_id=OLD.payment_id) BEGIN SELECT '
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_custody_insert BEFORE INSERT ON payment_custody WHEN EXISTS(SELECT 1 FROM '
 'owner_settlement_lines l JOIN payment_allocations a ON a.id=l.payment_allocation_id WHERE '
 'a.payment_id=NEW.payment_id) OR EXISTS(SELECT 1 FROM payment_correction_operations WHERE '
 'original_payment_id=NEW.payment_id) OR EXISTS(SELECT 1 FROM booking_economic_operations o JOIN '
 'payment_allocations a ON a.id=o.source_allocation_id WHERE a.payment_id=NEW.payment_id) BEGIN SELECT '
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_closed_lines_insert BEFORE INSERT ON owner_settlement_lines WHEN NOT '
 "EXISTS(SELECT 1 FROM owner_settlements WHERE id=NEW.settlement_id AND status='draft') BEGIN SELECT "
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_issued_insert_management_fee_invoice_lines BEFORE INSERT ON '
 'management_fee_invoice_lines WHEN EXISTS(SELECT 1 FROM management_fee_invoices WHERE id=NEW.invoice_id AND '
 "status='issued') BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_issued_insert_management_fee_invoice_sources BEFORE INSERT ON '
 'management_fee_invoice_sources WHEN EXISTS(SELECT 1 FROM management_fee_invoice_lines l JOIN '
 "management_fee_invoices i ON i.id=l.invoice_id WHERE l.id=NEW.line_id AND i.status='issued') BEGIN SELECT "
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_used_series_delete BEFORE DELETE ON invoice_series WHEN OLD.counter>0 '
 "BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_property_ownerships_update BEFORE UPDATE ON property_ownerships WHEN '
 '(EXISTS(SELECT 1 FROM owner_settlement_lines WHERE ownership_id=OLD.id)) AND NOT (NEW.id IS OLD.id AND '
 'NEW.property_id IS OLD.property_id AND NEW.owner_id IS OLD.owner_id AND NEW.ownership_percentage IS '
 'OLD.ownership_percentage AND NEW.rent_bank_account_id IS OLD.rent_bank_account_id AND NEW.effective_from '
 'IS OLD.effective_from AND NEW.created_at IS OLD.created_at AND NEW.updated_at IS OLD.updated_at AND '
 'NEW.effective_until IS NOT NULL AND NOT EXISTS(SELECT 1 FROM owner_settlement_lines l WHERE '
 "l.ownership_id=OLD.id AND COALESCE(json_extract(l.snapshot,'$.economic_end'),(SELECT "
 "date(e.expense_date,'+1 day') FROM expense_payments p JOIN expenses e ON e.id=p.expense_id WHERE "
 "p.id=l.expense_payment_id),'9999-12-31')>date(NEW.effective_until,'+1 day'))) BEGIN SELECT "
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_property_ownerships_delete BEFORE DELETE ON property_ownerships WHEN '
 'EXISTS(SELECT 1 FROM owner_settlement_lines WHERE ownership_id=OLD.id) BEGIN SELECT '
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_management_fee_terms_update BEFORE UPDATE ON management_fee_terms WHEN '
 '(EXISTS(SELECT 1 FROM owner_settlement_lines WHERE fee_terms_id=OLD.id)) AND NOT (NEW.id IS OLD.id AND '
 'NEW.property_id IS OLD.property_id AND NEW.owner_id IS OLD.owner_id AND NEW.effective_from IS '
 'OLD.effective_from AND NEW.fee_type IS OLD.fee_type AND NEW.percentage IS OLD.percentage AND '
 'NEW.fixed_amount IS OLD.fixed_amount AND NEW.minimum_amount IS OLD.minimum_amount AND NEW.vat_rate IS '
 'OLD.vat_rate AND NEW.withholding_rate IS OLD.withholding_rate AND NEW.created_at IS OLD.created_at AND '
 'NEW.effective_until IS NOT NULL AND NOT EXISTS(SELECT 1 FROM owner_settlement_lines l WHERE '
 "l.fee_terms_id=OLD.id AND COALESCE(json_extract(l.snapshot,'$.economic_end'),(SELECT "
 "date(e.expense_date,'+1 day') FROM expense_payments p JOIN expenses e ON e.id=p.expense_id WHERE "
 "p.id=l.expense_payment_id),'9999-12-31')>NEW.effective_until)) BEGIN SELECT "
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_management_fee_terms_delete BEFORE DELETE ON management_fee_terms WHEN '
 'EXISTS(SELECT 1 FROM owner_settlement_lines WHERE fee_terms_id=OLD.id) BEGIN SELECT '
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_settlement_charge_policies_update BEFORE UPDATE ON '
 'settlement_charge_policies WHEN (EXISTS(SELECT 1 FROM booking_charges WHERE type=OLD.charge_type AND '
 "lifecycle='posted')) BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_settlement_charge_policies_delete BEFORE DELETE ON '
 'settlement_charge_policies WHEN EXISTS(SELECT 1 FROM booking_charges WHERE type=OLD.charge_type AND '
 "lifecycle='posted') BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_economic_start_used BEFORE UPDATE ON bookings WHEN '
 '(NEW.economic_management_start IS NOT OLD.economic_management_start OR '
 'NEW.economic_management_start_configured_at IS NOT OLD.economic_management_start_configured_at) AND '
 "(EXISTS(SELECT 1 FROM booking_charges WHERE booking_id=OLD.id AND lifecycle='posted') OR EXISTS(SELECT 1 "
 "FROM payments WHERE booking_id=OLD.id AND lifecycle='posted')) BEGIN SELECT "
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_sepa_batch_groups_update BEFORE UPDATE ON sepa_batch_groups WHEN (1) '
 "BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_sepa_batch_groups_delete BEFORE DELETE ON sepa_batch_groups WHEN 1 BEGIN '
 "SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_sepa_export_artifacts_update BEFORE UPDATE ON sepa_export_artifacts WHEN '
 "(1) BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_sepa_export_artifacts_delete BEFORE DELETE ON sepa_export_artifacts WHEN '
 "1 BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_sepa_debits_update BEFORE UPDATE ON sepa_debits WHEN (1) AND NOT (NEW.id '
 'IS OLD.id AND NEW.group_id IS OLD.group_id AND NEW.booking_id IS OLD.booking_id AND NEW.mandate_id IS '
 'OLD.mandate_id AND NEW.creditor_profile_id IS OLD.creditor_profile_id AND NEW.retry_of_id IS '
 'OLD.retry_of_id AND NEW.amount IS OLD.amount AND NEW.currency IS OLD.currency AND '
 'NEW.requested_collection_date IS OLD.requested_collection_date AND NEW.end_to_end_id IS OLD.end_to_end_id '
 'AND NEW.remittance_information IS OLD.remittance_information AND NEW.snapshot IS OLD.snapshot AND '
 "NEW.created_at IS OLD.created_at AND ((OLD.status='prepared' AND NEW.status IN ('presented','cancelled')) "
 "OR (OLD.status='presented' AND NEW.status='collected') OR (OLD.status='collected' AND "
 "NEW.status='returned')) AND (OLD.payment_id IS NULL OR NEW.payment_id IS OLD.payment_id) AND "
 '(OLD.collected_at IS NULL OR NEW.collected_at IS OLD.collected_at)) BEGIN SELECT '
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_sepa_debits_delete BEFORE DELETE ON sepa_debits WHEN 1 BEGIN SELECT '
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_sepa_batches_update BEFORE UPDATE ON sepa_batches WHEN (1) AND NOT '
 '(NEW.id IS OLD.id AND NEW.reference IS OLD.reference AND NEW.request_key IS OLD.request_key AND NEW.period '
 'IS OLD.period AND NEW.requested_collection_date IS OLD.requested_collection_date AND NEW.created_at IS '
 "OLD.created_at AND ((OLD.status=NEW.status) OR (OLD.status='prepared' AND NEW.status IN "
 "('exported','cancelled')) OR (OLD.status='exported' AND NEW.status IN ('presented','cancelled')) OR "
 "(OLD.status IN ('presented','partially_collected','collected') AND NEW.status IN "
 "('partially_collected','collected','cancelled'))) AND (OLD.exported_at IS NULL OR NEW.exported_at IS "
 'OLD.exported_at) AND (OLD.presented_at IS NULL OR NEW.presented_at IS OLD.presented_at)) BEGIN SELECT '
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_sepa_batches_delete BEFORE DELETE ON sepa_batches WHEN 1 BEGIN SELECT '
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_sepa_debit_charge_allocations_update BEFORE UPDATE ON '
 'sepa_debit_charge_allocations WHEN (1) AND NOT (NEW.id IS OLD.id AND NEW.debit_id IS OLD.debit_id AND '
 'NEW.charge_id IS OLD.charge_id AND NEW.amount IS OLD.amount AND OLD.reserved=1 AND NEW.reserved=0 AND '
 "EXISTS(SELECT 1 FROM sepa_debits WHERE id=OLD.debit_id AND status IN ('returned','cancelled'))) BEGIN "
 "SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_sepa_debit_charge_allocations_delete BEFORE DELETE ON '
 "sepa_debit_charge_allocations WHEN 1 BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_owner_bank_accounts_update BEFORE UPDATE ON owner_bank_accounts WHEN '
 '((EXISTS(SELECT 1 FROM owner_payouts WHERE bank_account_id=OLD.id) OR EXISTS(SELECT 1 FROM '
 'sepa_batch_groups WHERE bank_account_id=OLD.id))) AND NOT (NEW.id IS OLD.id AND NEW.owner_id IS '
 'OLD.owner_id AND NEW.account_holder_name IS OLD.account_holder_name AND NEW.iban IS OLD.iban AND NEW.bic '
 'IS OLD.bic AND NEW.alias IS OLD.alias AND NEW.currency IS OLD.currency AND NEW.created_at IS '
 "OLD.created_at) BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_owner_bank_accounts_delete BEFORE DELETE ON owner_bank_accounts WHEN '
 '(EXISTS(SELECT 1 FROM owner_payouts WHERE bank_account_id=OLD.id) OR EXISTS(SELECT 1 FROM '
 "sepa_batch_groups WHERE bank_account_id=OLD.id)) BEGIN SELECT RAISE(ABORT,'economic_history_protected'); "
 'END',
 'CREATE TRIGGER IF NOT EXISTS a01_sepa_creditor_profiles_update BEFORE UPDATE ON sepa_creditor_profiles '
 'WHEN ((EXISTS(SELECT 1 FROM sepa_batch_groups WHERE creditor_profile_id=OLD.id))) AND NOT (NEW.id IS '
 'OLD.id AND NEW.creditor_name IS OLD.creditor_name AND NEW.creditor_identifier IS OLD.creditor_identifier '
 'AND NEW.owner_id IS OLD.owner_id AND NEW.bank_account_id IS OLD.bank_account_id AND NEW.scheme IS '
 'OLD.scheme AND NEW.created_at IS OLD.created_at AND NEW.mandate_reference_counter IS '
 "OLD.mandate_reference_counter) BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_sepa_creditor_profiles_delete BEFORE DELETE ON sepa_creditor_profiles '
 'WHEN (EXISTS(SELECT 1 FROM sepa_batch_groups WHERE creditor_profile_id=OLD.id)) BEGIN SELECT '
 "RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_sepa_mandates_update BEFORE UPDATE ON sepa_mandates WHEN '
 "((OLD.status!='draft')) AND NOT (NEW.id IS OLD.id AND NEW.creditor_profile_id IS OLD.creditor_profile_id "
 'AND NEW.person_id IS OLD.person_id AND NEW.mandate_reference IS OLD.mandate_reference AND NEW.created_at '
 "IS OLD.created_at AND NEW.status!='draft' AND (OLD.last_used_at IS NULL OR "
 "NEW.last_used_at>=OLD.last_used_at)) BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_sepa_mandates_delete BEFORE DELETE ON sepa_mandates WHEN '
 "(OLD.status!='draft') BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_booking_sepa_mandates_update BEFORE UPDATE ON booking_sepa_mandates WHEN '
 '((1)) AND NOT (NEW.id IS OLD.id AND NEW.booking_id IS OLD.booking_id AND NEW.mandate_id IS OLD.mandate_id '
 "AND NEW.created_at IS OLD.created_at) BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_booking_sepa_mandates_delete BEFORE DELETE ON booking_sepa_mandates WHEN '
 "(1) BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_booking_operations_update BEFORE UPDATE ON booking_economic_operations '
 "WHEN 1 BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_booking_operations_delete BEFORE DELETE ON booking_economic_operations '
 "WHEN 1 BEGIN SELECT RAISE(ABORT,'economic_history_protected'); END",
 'CREATE TRIGGER IF NOT EXISTS a01_booking_operation_validate BEFORE INSERT ON booking_economic_operations '
 'BEGIN \n'
 " SELECT CASE WHEN NEW.amount!=ROUND(NEW.amount,2) OR (NEW.kind!='extraordinary' AND NOT EXISTS(SELECT 1 "
 'FROM payment_allocations a JOIN payments p ON p.id=a.payment_id JOIN booking_charges c ON c.id=a.charge_id '
 'WHERE a.id=NEW.source_allocation_id AND p.booking_id=NEW.booking_id AND c.booking_id=NEW.booking_id AND '
 "c.type='security_deposit' AND c.lifecycle='posted' AND p.lifecycle='posted' AND p.direction='receipt' AND "
 "p.currency='EUR' AND NEW.effective_date>=p.effective_date)) THEN RAISE(ABORT,'invalid_deposit_source') "
 'END;\n'
 " SELECT CASE WHEN NEW.kind IN ('authorize_refund','retain','apply') AND NEW.parent_id IS NULL AND "
 'ROUND(NEW.amount,2)>ROUND((SELECT amount FROM payment_allocations WHERE '
 'id=NEW.source_allocation_id)-COALESCE((SELECT SUM(a.amount) FROM payment_allocations a JOIN payments p ON '
 'p.id=a.payment_id JOIN payment_allocations src ON src.id=NEW.source_allocation_id WHERE '
 "a.charge_id=src.charge_id AND p.corrects_payment_id=src.payment_id AND p.direction='refund' AND "
 "p.lifecycle='posted' AND NOT EXISTS(SELECT 1 FROM booking_economic_operations o WHERE "
 'o.payment_id=p.id)),0)-COALESCE((SELECT SUM(amount) FROM booking_economic_operations WHERE kind IN '
 "('authorize_refund','retain') AND source_allocation_id=NEW.source_allocation_id),0)+COALESCE((SELECT "
 "SUM(amount) FROM booking_economic_operations WHERE kind IN ('cancel_refund','release_retention') AND "
 'source_allocation_id=NEW.source_allocation_id),0)-COALESCE((SELECT SUM(amount) FROM '
 "booking_economic_operations WHERE kind IN ('apply') AND source_allocation_id=NEW.source_allocation_id AND "
 "parent_id IS NULL),0),2) THEN RAISE(ABORT,'deposit_not_available') END;\n"
 ' SELECT CASE WHEN NEW.parent_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM booking_economic_operations p '
 'WHERE p.id=NEW.parent_id AND p.booking_id=NEW.booking_id AND '
 'p.source_allocation_id=NEW.source_allocation_id AND NEW.effective_date>=p.effective_date AND '
 "((p.kind='authorize_refund' AND NEW.kind IN ('refund','cancel_refund')) OR (p.kind='retain' AND NEW.kind "
 "IN ('apply','release_retention'))) AND ROUND(NEW.amount+COALESCE((SELECT SUM(amount) FROM "
 'booking_economic_operations WHERE parent_id=p.id),0),2)<=p.amount) THEN '
 "RAISE(ABORT,'invalid_deposit_parent_or_limit') END;\n"
 " SELECT CASE WHEN NEW.kind='refund' AND NOT EXISTS(SELECT 1 FROM payments p JOIN payment_allocations a ON "
 'a.id=NEW.source_allocation_id WHERE p.id=NEW.payment_id AND p.corrects_payment_id=a.payment_id AND '
 "p.booking_id=NEW.booking_id AND p.lifecycle='posted' AND p.direction='refund' AND "
 "p.method!='sepa_direct_debit' AND p.amount=NEW.amount AND p.effective_date=NEW.effective_date) THEN "
 "RAISE(ABORT,'invalid_real_deposit_refund') END;\n"
 " SELECT CASE WHEN NEW.kind='apply' AND (NOT EXISTS(SELECT 1 FROM booking_charges c WHERE "
 'c.id=NEW.target_charge_id AND c.booking_id=NEW.booking_id AND c.type NOT IN '
 "('security_deposit','reservation_deposit','deposit_retention') AND c.lifecycle='posted' AND "
 "c.direction='debit' AND c.currency='EUR') OR EXISTS(SELECT 1 FROM owner_settlement_lines WHERE "
 'payment_allocation_id=NEW.target_allocation_id) OR COALESCE((SELECT amount FROM payment_allocations WHERE '
 "id=NEW.target_allocation_id),0)!=CAST(json_extract(NEW.snapshot,'$.target_before') AS NUMERIC)) THEN "
 "RAISE(ABORT,'invalid_deposit_application') END;\n"
 " SELECT CASE WHEN NEW.kind='extraordinary' AND NOT EXISTS(SELECT 1 FROM booking_charges WHERE "
 "id=NEW.target_charge_id AND booking_id=NEW.booking_id AND type='extraordinary' AND amount=NEW.amount AND "
 "lifecycle='posted') THEN RAISE(ABORT,'invalid_extraordinary_charge') END;\n"
 ' SELECT CASE WHEN EXISTS(SELECT 1 FROM owner_settlement_lines WHERE '
 "payment_allocation_id=NEW.source_allocation_id) THEN RAISE(ABORT,'settled_deposit_is_protected') END;\n"
 ' END',
 'CREATE TRIGGER IF NOT EXISTS a01_booking_operation_apply AFTER INSERT ON booking_economic_operations '
 'BEGIN\n'
 " UPDATE payment_allocations SET amount=ROUND(amount+NEW.amount,2) WHERE NEW.kind='apply' AND "
 'id=NEW.target_allocation_id;\n'
 ' INSERT INTO payment_allocations(id,payment_id,charge_id,amount)\n'
 ' SELECT NEW.target_allocation_id,src.payment_id,NEW.target_charge_id,NEW.amount FROM payment_allocations '
 "src WHERE NEW.kind='apply' AND src.id=NEW.source_allocation_id AND NOT EXISTS(SELECT 1 FROM "
 'payment_allocations WHERE id=NEW.target_allocation_id);\n'
 ' INSERT INTO payment_allocations(payment_id,charge_id,amount)\n'
 " SELECT NEW.payment_id,src.charge_id,NEW.amount FROM payment_allocations src WHERE NEW.kind='refund' AND "
 'src.id=NEW.source_allocation_id;\n'
 ' END',
 'CREATE TRIGGER IF NOT EXISTS a01_charge_allocation_bounds_insert BEFORE INSERT ON payment_allocations '
 'BEGIN \n'
 ' SELECT CASE WHEN NEW.amount!=ROUND(NEW.amount,2) OR\n'
 " ROUND((SELECT CASE WHEN direction='receipt' THEN NEW.amount ELSE -NEW.amount END FROM payments WHERE "
 "id=NEW.payment_id)+COALESCE((SELECT SUM(CASE WHEN p.direction='receipt' THEN a.amount ELSE -a.amount END) "
 'FROM payment_allocations a JOIN payments p ON p.id=a.payment_id WHERE a.charge_id=NEW.charge_id AND '
 "p.lifecycle='posted' ),0),2)>(SELECT amount FROM booking_charges WHERE id=NEW.charge_id)-COALESCE((SELECT "
 'SUM(o.amount) FROM booking_economic_operations o JOIN payment_allocations a ON a.id=o.source_allocation_id '
 "WHERE o.kind='refund' AND a.charge_id=NEW.charge_id),0)\n"
 " THEN RAISE(ABORT,'charge_overallocated') END;\n"
 " SELECT CASE WHEN (SELECT direction FROM payments WHERE id=NEW.payment_id)='refund' AND "
 'NEW.amount>COALESCE((SELECT original.amount-COALESCE((SELECT SUM(a.amount) FROM payment_allocations a JOIN '
 'payments p ON p.id=a.payment_id WHERE p.corrects_payment_id=original.payment_id AND '
 "a.charge_id=NEW.charge_id AND p.direction='refund' AND p.lifecycle='posted' ),0)-COALESCE((SELECT "
 "SUM(amount) FROM booking_economic_operations WHERE source_allocation_id=original.id AND kind='apply'),0) "
 'FROM payment_allocations original JOIN payments refund ON refund.corrects_payment_id=original.payment_id '
 'WHERE refund.id=NEW.payment_id AND original.charge_id=NEW.charge_id),0) THEN '
 "RAISE(ABORT,'refund_exceeds_original') END;\n"
 " SELECT CASE WHEN (SELECT direction FROM payments WHERE id=NEW.payment_id)='refund' AND NOT EXISTS(SELECT "
 '1 FROM booking_economic_operations WHERE payment_id=NEW.payment_id) AND EXISTS(SELECT 1 FROM '
 'payment_allocations src JOIN payments p ON p.corrects_payment_id=src.payment_id WHERE p.id=NEW.payment_id '
 'AND src.charge_id=NEW.charge_id AND ROUND(COALESCE((SELECT SUM(CASE WHEN kind IN '
 "('authorize_refund','retain') THEN amount WHEN kind IN ('cancel_refund','release_retention','refund') OR "
 "(kind='apply' AND parent_id IS NOT NULL) THEN -amount ELSE 0 END) FROM booking_economic_operations WHERE "
 "source_allocation_id=src.id),0),2)>0) THEN RAISE(ABORT,'release_deposit_reservations_before_bank_return') "
 'END;\n'
 " SELECT CASE WHEN EXISTS(SELECT 1 FROM booking_economic_operations o WHERE o.kind='apply' AND "
 'o.target_allocation_id=NEW.id AND (o.target_charge_id!=NEW.charge_id OR NOT EXISTS(SELECT 1 FROM '
 'payment_allocations src WHERE src.id=o.source_allocation_id AND src.payment_id=NEW.payment_id))) THEN '
 "RAISE(ABORT,'application_allocation_mismatch') END;\n"
 '  END',
 'CREATE TRIGGER IF NOT EXISTS a01_charge_allocation_bounds_update BEFORE UPDATE ON payment_allocations '
 'BEGIN \n'
 ' SELECT CASE WHEN NEW.amount!=ROUND(NEW.amount,2) OR\n'
 " ROUND((SELECT CASE WHEN direction='receipt' THEN NEW.amount ELSE -NEW.amount END FROM payments WHERE "
 "id=NEW.payment_id)+COALESCE((SELECT SUM(CASE WHEN p.direction='receipt' THEN a.amount ELSE -a.amount END) "
 'FROM payment_allocations a JOIN payments p ON p.id=a.payment_id WHERE a.charge_id=NEW.charge_id AND '
 "p.lifecycle='posted' AND a.id!=OLD.id),0),2)>(SELECT amount FROM booking_charges WHERE "
 'id=NEW.charge_id)-COALESCE((SELECT SUM(o.amount) FROM booking_economic_operations o JOIN '
 "payment_allocations a ON a.id=o.source_allocation_id WHERE o.kind='refund' AND "
 'a.charge_id=NEW.charge_id),0)\n'
 " THEN RAISE(ABORT,'charge_overallocated') END;\n"
 " SELECT CASE WHEN (SELECT direction FROM payments WHERE id=NEW.payment_id)='refund' AND "
 'NEW.amount>COALESCE((SELECT original.amount-COALESCE((SELECT SUM(a.amount) FROM payment_allocations a JOIN '
 'payments p ON p.id=a.payment_id WHERE p.corrects_payment_id=original.payment_id AND '
 "a.charge_id=NEW.charge_id AND p.direction='refund' AND p.lifecycle='posted' AND "
 'a.id!=OLD.id),0)-COALESCE((SELECT SUM(amount) FROM booking_economic_operations WHERE '
 "source_allocation_id=original.id AND kind='apply'),0) FROM payment_allocations original JOIN payments "
 'refund ON refund.corrects_payment_id=original.payment_id WHERE refund.id=NEW.payment_id AND '
 "original.charge_id=NEW.charge_id),0) THEN RAISE(ABORT,'refund_exceeds_original') END;\n"
 " SELECT CASE WHEN (SELECT direction FROM payments WHERE id=NEW.payment_id)='refund' AND NOT EXISTS(SELECT "
 '1 FROM booking_economic_operations WHERE payment_id=NEW.payment_id) AND EXISTS(SELECT 1 FROM '
 'payment_allocations src JOIN payments p ON p.corrects_payment_id=src.payment_id WHERE p.id=NEW.payment_id '
 'AND src.charge_id=NEW.charge_id AND ROUND(COALESCE((SELECT SUM(CASE WHEN kind IN '
 "('authorize_refund','retain') THEN amount WHEN kind IN ('cancel_refund','release_retention','refund') OR "
 "(kind='apply' AND parent_id IS NOT NULL) THEN -amount ELSE 0 END) FROM booking_economic_operations WHERE "
 "source_allocation_id=src.id),0),2)>0) THEN RAISE(ABORT,'release_deposit_reservations_before_bank_return') "
 'END;\n'
 " SELECT CASE WHEN EXISTS(SELECT 1 FROM booking_economic_operations o WHERE o.kind='apply' AND "
 'o.target_allocation_id=NEW.id AND (o.target_charge_id!=NEW.charge_id OR NOT EXISTS(SELECT 1 FROM '
 'payment_allocations src WHERE src.id=o.source_allocation_id AND src.payment_id=NEW.payment_id))) THEN '
 "RAISE(ABORT,'application_allocation_mismatch') END;\n"
 '  END',
 'CREATE TRIGGER IF NOT EXISTS a01_expense_identity BEFORE INSERT ON expenses BEGIN SELECT CASE WHEN '
 'NEW.request_key IS NULL OR length(NEW.request_key)!=36 OR NEW.fingerprint IS NULL OR '
 "length(NEW.fingerprint)!=64 THEN RAISE(ABORT,'expense_request_identity_required') END; END"]
PREFLIGHT = [('allocation_parent', "SELECT COUNT(*) FROM payment_allocations a JOIN payments p ON p.id=a.payment_id JOIN booking_charges c ON c.id=a.charge_id WHERE p.booking_id!=c.booking_id OR p.currency!=c.currency OR a.amount<=0 OR (p.lifecycle='posted' AND c.lifecycle!='posted')"), ('payment_overallocated', 'SELECT COUNT(*) FROM (SELECT p.id FROM payments p JOIN payment_allocations a ON a.payment_id=p.id GROUP BY p.id HAVING ROUND(SUM(a.amount),2)>p.amount)'), ('expense_total', 'SELECT COUNT(*) FROM expenses WHERE ROUND(base_amount+vat_amount-withholding_amount,2)!=total_amount'), ('closed_lines_parent', 'SELECT COUNT(*) FROM owner_settlement_lines l JOIN owner_settlements s ON s.id=l.settlement_id WHERE l.owner_id!=s.owner_id'), ('posted_dates', "SELECT COUNT(*) FROM payments WHERE (lifecycle='posted' AND posted_at IS NULL) OR (lifecycle='void' AND voided_at IS NULL)")]
OLD_PAYMENT_TRIGGER = "CREATE TRIGGER corrected_payment_immutable BEFORE UPDATE ON payments\n        WHEN EXISTS(SELECT 1 FROM payment_correction_operations WHERE original_payment_id=OLD.id)\n        BEGIN SELECT RAISE(ABORT,'corrected_payment_immutable'); END"

def upgrade():
    connection=op.get_bind()
    versions=list(connection.execute(sa.text('SELECT version_num FROM alembic_version')).scalars())
    if set(versions) not in ({'70a1b2c3d4e5'}, {'70a1b2c3d4e5', 'a01729dbe348'}):
        raise RuntimeError('Unexpected economic revision; no migration has been applied.')
    from backend.database.shared_billing_schema_v1 import ensure
    ensure(connection)
    if connection.exec_driver_sql('PRAGMA integrity_check').scalar()!='ok':
        raise RuntimeError('SQLite integrity check failed; no automatic repair.')
    if connection.exec_driver_sql('PRAGMA foreign_key_check').fetchone():
        raise RuntimeError('Foreign key inconsistency; historical data must be reviewed without automatic repair.')
    for name,query in PREFLIGHT:
        if connection.exec_driver_sql(query).scalar():
            raise RuntimeError('Historical preflight failed: '+name)
    if not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql('BEGIN IMMEDIATE')
    op.add_column('expenses',sa.Column('request_key',sa.String(36),nullable=True))
    op.add_column('expenses',sa.Column('fingerprint',sa.String(64),nullable=True))
    op.create_index('uq_expenses_request_key','expenses',['request_key'],unique=True,sqlite_where=sa.text('request_key IS NOT NULL'))
    for statement in DDL: connection.exec_driver_sql(statement)
    connection.exec_driver_sql('DROP TRIGGER IF EXISTS corrected_payment_immutable')
    for statement in SQL: connection.exec_driver_sql(statement)

def downgrade():
    connection=op.get_bind()
    if connection.exec_driver_sql('SELECT COUNT(*) FROM booking_economic_operations').scalar() or connection.exec_driver_sql('SELECT COUNT(*) FROM expenses WHERE request_key IS NOT NULL').scalar():
        raise RuntimeError('Cannot remove economic decisions or request identities. Preserve the database and use a forward recovery.')
    if not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql('BEGIN IMMEDIATE')
    for statement in SQL:
        name=statement.split('EXISTS ',1)[1].split()[0]
        if name.startswith('a01_'): connection.exec_driver_sql('DROP TRIGGER IF EXISTS '+name)
    connection.exec_driver_sql('CREATE '+OLD_PAYMENT_TRIGGER.removeprefix('CREATE '))
    op.drop_table('booking_economic_operations')
    op.drop_index('uq_expenses_request_key',table_name='expenses')
    op.drop_column('expenses','fingerprint')
    op.drop_column('expenses','request_key')
