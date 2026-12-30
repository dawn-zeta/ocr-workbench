from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db_models import ArchiveSettings, Document, utc_now_iso
from app.schemas import ArchiveCycle, ArchiveRunResponse, ArchiveSettingsOut, ArchiveSettingsPayload


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _as_local_now(now: datetime | None) -> datetime:
    current = now or datetime.now().astimezone()
    if current.tzinfo is None:
        return current.astimezone()
    return current.astimezone()


def _scheduled_local(current: datetime, year: int, month_index: int, day: int) -> datetime:
    total_months = year * 12 + month_index
    normalized_year, normalized_month = divmod(total_months, 12)
    return datetime(normalized_year, normalized_month + 1, day, tzinfo=current.tzinfo)


def previous_archive_date(settings: ArchiveSettings, now: datetime | None = None) -> datetime:
    current = _as_local_now(now)
    if settings.cycle == "monthly":
        this_month = _scheduled_local(current, current.year, current.month - 1, settings.day)
        if this_month.timestamp() <= current.timestamp():
            return this_month
        return _scheduled_local(current, current.year, current.month - 2, settings.day)
    this_year = _scheduled_local(current, current.year, settings.month - 1, settings.day)
    if this_year.timestamp() <= current.timestamp():
        return this_year
    return _scheduled_local(current, current.year - 1, settings.month - 1, settings.day)


def is_archive_due(settings: ArchiveSettings, now: datetime | None = None) -> bool:
    if not settings.enabled:
        return False
    anchor = _parse_iso(settings.last_checked_at)
    if anchor is None:
        return False
    current = _as_local_now(now)
    return previous_archive_date(settings, current).timestamp() > anchor.timestamp()


def _settings_out(row: ArchiveSettings) -> ArchiveSettingsOut:
    cycle: ArchiveCycle = "yearly" if row.cycle == "yearly" else "monthly"
    return ArchiveSettingsOut(
        enabled=bool(row.enabled),
        cycle=cycle,
        month=int(row.month),
        day=int(row.day),
        last_checked_at=row.last_checked_at or utc_now_iso(),
        last_archive_at=row.last_archive_at,
    )


def get_archive_settings_row(db: Session) -> ArchiveSettings:
    row = db.get(ArchiveSettings, 1)
    if row is not None:
        return row
    now = utc_now_iso()
    row = ArchiveSettings(
        id=1,
        enabled=1,
        cycle="monthly",
        month=1,
        day=1,
        last_checked_at=now,
        last_archive_at=None,
        updated_at=now,
    )
    db.add(row)
    db.commit()
    return row


def build_archive_settings(db: Session) -> ArchiveSettingsOut:
    return _settings_out(get_archive_settings_row(db))


def update_archive_settings(db: Session, payload: ArchiveSettingsPayload) -> ArchiveSettingsOut:
    row = get_archive_settings_row(db)
    now = utc_now_iso()
    row.enabled = 1 if payload.enabled else 0
    row.cycle = "yearly" if payload.cycle == "yearly" else "monthly"
    row.month = max(1, min(12, int(payload.month)))
    row.day = max(1, min(28, int(payload.day)))
    row.last_checked_at = now
    row.updated_at = now
    db.commit()
    return _settings_out(row)


def run_archive(db: Session, force: bool = False, now: datetime | None = None) -> ArchiveRunResponse:
    row = get_archive_settings_row(db)
    if not force and not is_archive_due(row, now):
        return ArchiveRunResponse(archived_count=0, settings=_settings_out(row))

    current_iso = utc_now_iso()
    current_dt = _parse_iso(current_iso) or datetime.now(timezone.utc)
    rows = db.scalars(
        select(Document).where(Document.archived_at.is_(None), Document.status == "calculated")
    ).all()

    archived_count = 0
    for doc in rows:
        calculated_dt = _parse_iso(doc.calculated_at)
        if calculated_dt is not None and calculated_dt > current_dt:
            continue
        doc.archived_at = current_iso
        doc.updated_at = current_iso
        archived_count += 1

    row.last_checked_at = current_iso
    if archived_count > 0:
        row.last_archive_at = current_iso
    row.updated_at = current_iso
    db.commit()
    return ArchiveRunResponse(archived_count=archived_count, settings=_settings_out(row))
