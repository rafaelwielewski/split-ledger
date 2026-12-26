from django.db import migrations

# The application already posts balanced entries. These guards make a future bug, or a manual UPDATE, fail loudly.
GUARDS = """
CREATE FUNCTION ledger_is_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'ledger_entries is append-only' USING ERRCODE = 'integrity_constraint_violation';
END $$;

CREATE TRIGGER ledger_append_only BEFORE UPDATE OR DELETE ON ledger_entries
    FOR EACH ROW EXECUTE FUNCTION ledger_is_append_only();

CREATE FUNCTION ledger_must_balance() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (SELECT sum(amount) FROM ledger_entries WHERE operation_id = NEW.operation_id) <> 0 THEN
        RAISE EXCEPTION 'operation % does not sum to zero', NEW.operation_id
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER ledger_balanced AFTER INSERT ON ledger_entries
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ledger_must_balance();
"""

REMOVE_GUARDS = """
DROP TRIGGER ledger_balanced ON ledger_entries;
DROP TRIGGER ledger_append_only ON ledger_entries;
DROP FUNCTION ledger_must_balance();
DROP FUNCTION ledger_is_append_only();
"""


class Migration(migrations.Migration):
    dependencies = [('app', '0001_initial')]
    operations = [migrations.RunSQL(GUARDS, REMOVE_GUARDS)]
