from app.core.database import Base
import app.models  # noqa: F401


def test_expected_tables_registered_in_metadata():
    expected = {"providers", "service_configs", "webhooks", "jobs", "job_logs"}
    assert set(Base.metadata.tables.keys()) == expected


def test_no_foreign_keys_in_any_table():
    for table_name, table in Base.metadata.tables.items():
        assert len(table.foreign_keys) == 0, f"Bảng '{table_name}' không được phép có ForeignKey"


def test_audit_timestamps_present():
    for table_name in ("providers", "service_configs", "webhooks"):
        cols = Base.metadata.tables[table_name].c
        assert "created_at" in cols
        assert "updated_at" in cols

    for table_name in ("jobs", "job_logs"):
        cols = Base.metadata.tables[table_name].c
        assert "created_at" in cols


def test_service_configs_constraints_and_indexes():
    table = Base.metadata.tables["service_configs"]
    unique_names = {c.name for c in table.constraints if hasattr(c, "columns") and len(c.columns) == 2}
    assert "uq_service_configs_service_code_code" in unique_names

    index_names = {idx.name for idx in table.indexes}
    assert "uq_service_configs_default_per_service" in index_names
    assert any("provider_id" in [col.name for col in idx.columns] for idx in table.indexes)


def test_jobs_and_job_logs_indexes():
    jobs_table = Base.metadata.tables["jobs"]
    jobs_index_names = {idx.name for idx in jobs_table.indexes}
    assert "ix_jobs_service_code_created_at" in jobs_index_names
    assert "ix_jobs_status_created_at" in jobs_index_names
    assert "ix_jobs_external_id" in jobs_index_names
    assert any("service_config_id" in [col.name for col in idx.columns] for idx in jobs_table.indexes)

    job_logs_table = Base.metadata.tables["job_logs"]
    assert any("job_id" in [col.name for col in idx.columns] for idx in job_logs_table.indexes)
