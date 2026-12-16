from django.db import migrations, models

from clinical.models import GENESIS_AUDIT_SHA256, audit_event_digest

PG_CREATE_FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION clinical_audit_event_immutable()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'ClinicalAuditEvent is append-only; % is forbidden.', TG_OP
        USING ERRCODE = 'check_violation';
END;
$$ LANGUAGE plpgsql;
"""

PG_CREATE_TRIGGER_SQL = """
DROP TRIGGER IF EXISTS clinical_audit_event_no_update_or_delete ON clinical_clinicalauditevent;
CREATE TRIGGER clinical_audit_event_no_update_or_delete
BEFORE UPDATE OR DELETE ON clinical_clinicalauditevent
FOR EACH ROW EXECUTE FUNCTION clinical_audit_event_immutable();
"""

PG_DROP_TRIGGER_SQL = """
DROP TRIGGER IF EXISTS clinical_audit_event_no_update_or_delete ON clinical_clinicalauditevent;
DROP FUNCTION IF EXISTS clinical_audit_event_immutable();
"""

SQLITE_CREATE_TRIGGER_SQL = """
CREATE TRIGGER IF NOT EXISTS clinical_audit_event_no_update
BEFORE UPDATE ON clinical_clinicalauditevent
BEGIN
    SELECT RAISE(ABORT, 'ClinicalAuditEvent is append-only; UPDATE is forbidden.');
END;
"""

SQLITE_DROP_TRIGGER_SQL = """
DROP TRIGGER IF EXISTS clinical_audit_event_no_update;
"""


def backfill_audit_chain(apps, schema_editor):
    ClinicalAuditEvent = apps.get_model("clinical", "ClinicalAuditEvent")
    org_ids = (
        ClinicalAuditEvent.objects.order_by("organization_id")
        .values_list("organization_id", flat=True)
        .distinct()
    )
    for org_id in org_ids:
        prev_hash = GENESIS_AUDIT_SHA256
        seq = 0
        rows = ClinicalAuditEvent.objects.filter(organization_id=org_id).order_by(
            "created_at", "id"
        )
        for row in rows:
            seq += 1
            digest = audit_event_digest(
                event_id=row.id,
                organization_id=row.organization_id,
                sequence=seq,
                prev_event_sha256=prev_hash,
                actor_role=row.actor_role,
                event_type=row.event_type,
                packet_id=row.packet_id,
                export_id=row.export_id,
                metadata=row.metadata,
                created_at=row.created_at,
            )
            ClinicalAuditEvent.objects.filter(pk=row.pk).update(
                sequence=seq,
                prev_event_sha256=prev_hash,
                event_sha256=digest,
            )
            prev_hash = digest


def install_audit_immutability_triggers(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    if vendor == "postgresql":
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(PG_CREATE_FUNCTION_SQL)
            cursor.execute(PG_CREATE_TRIGGER_SQL)
    elif vendor == "sqlite":
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(SQLITE_CREATE_TRIGGER_SQL)


def drop_audit_immutability_triggers(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    if vendor == "postgresql":
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(PG_DROP_TRIGGER_SQL)
    elif vendor == "sqlite":
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(SQLITE_DROP_TRIGGER_SQL)


class Migration(migrations.Migration):
    dependencies = [
        ("clinical", "0006_fhirexportdispatch_lease_fencing"),
    ]

    operations = [
        migrations.AddField(
            model_name="clinicalauditevent",
            name="sequence",
            field=models.PositiveBigIntegerField(null=True),
        ),
        migrations.AddField(
            model_name="clinicalauditevent",
            name="prev_event_sha256",
            field=models.CharField(max_length=64, null=True),
        ),
        migrations.AddField(
            model_name="clinicalauditevent",
            name="event_sha256",
            field=models.CharField(max_length=64, null=True),
        ),
        migrations.RunPython(backfill_audit_chain, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="clinicalauditevent",
            name="sequence",
            field=models.PositiveBigIntegerField(),
        ),
        migrations.AlterField(
            model_name="clinicalauditevent",
            name="prev_event_sha256",
            field=models.CharField(max_length=64),
        ),
        migrations.AlterField(
            model_name="clinicalauditevent",
            name="event_sha256",
            field=models.CharField(max_length=64),
        ),
        migrations.AddIndex(
            model_name="clinicalauditevent",
            index=models.Index(
                fields=["organization", "sequence"],
                name="clinical_cl_organiz_c111c1_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="clinicalauditevent",
            constraint=models.UniqueConstraint(
                fields=("organization", "sequence"),
                name="clinical_audit_org_sequence_unique",
            ),
        ),
        migrations.AddConstraint(
            model_name="clinicalauditevent",
            constraint=models.CheckConstraint(
                condition=models.Q(("sequence__gte", 1)),
                name="clinical_audit_positive_sequence",
            ),
        ),
        migrations.AddConstraint(
            model_name="clinicalauditevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("sequence", 1), _negated=True),
                    ("prev_event_sha256", GENESIS_AUDIT_SHA256),
                    _connector="OR",
                ),
                name="clinical_audit_genesis_prev_hash",
            ),
        ),
        migrations.RunPython(
            install_audit_immutability_triggers,
            drop_audit_immutability_triggers,
        ),
    ]
