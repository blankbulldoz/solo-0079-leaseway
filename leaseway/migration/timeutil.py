"""交班点 UTC 时间解析。

交班点必须带明确时区（``Z`` 或 ``+08:00`` 这类偏移）；裸日期时间无法
判定 UTC 时刻，迁移直接拒绝，避免把本地时间误当 UTC。
"""

from datetime import datetime, timezone

from leaseway.errors import Invalid


def parse_utc(value, label='交班点'):
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise Invalid(f'{label}不能为空')
        candidate = text[:-1] + '+00:00' if text.endswith('Z') else text
        try:
            moment = datetime.fromisoformat(candidate)
        except ValueError as exc:
            raise Invalid(f'{label}需为带时区的 ISO 8601 UTC 时间，例如 2026-12-06T08:00:00Z') from exc
    else:
        raise Invalid(f'{label}需为 ISO 8601 字符串')
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise Invalid(f'{label}必须带明确 UTC 偏移（使用 Z 或 +00:00），不能是无时区时间')
    return moment.astimezone(timezone.utc)


def iso_utc(moment):
    return moment.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
