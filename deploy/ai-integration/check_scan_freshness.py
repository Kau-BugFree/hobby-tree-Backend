"""Reject stale, future-dated, or unreviewed scanner/DB evidence."""
from datetime import datetime, timedelta, timezone


SCANNER_VERSION = '0.77.0'


def timestamp(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.utcoffset() is None:
        raise ValueError('TIMEZONE_REQUIRED')
    return result


def validate(report, metadata, now=None):
    now = now or datetime.now(timezone.utc)
    if report.get('Trivy', {}).get('Version') != SCANNER_VERSION:
        raise ValueError('UNREVIEWED_SCANNER')
    if metadata.get('Version') != 2:
        raise ValueError('DB_METADATA_REQUIRED')
    created = timestamp(report['CreatedAt'])
    updated = timestamp(metadata['UpdatedAt'])
    downloaded = timestamp(metadata['DownloadedAt'])
    next_update = timestamp(metadata['NextUpdate'])
    tolerance = timedelta(minutes=5)
    if not -tolerance <= now - created <= timedelta(hours=24):
        raise ValueError('SCAN_STALE_OR_FUTURE')
    if not -tolerance <= now - updated <= timedelta(hours=48):
        raise ValueError('DB_STALE_OR_FUTURE')
    if not -tolerance <= now - downloaded <= timedelta(hours=24):
        raise ValueError('DB_DOWNLOAD_STALE_OR_FUTURE')
    if not updated < next_update or now > next_update:
        raise ValueError('DB_UPDATE_REQUIRED')
