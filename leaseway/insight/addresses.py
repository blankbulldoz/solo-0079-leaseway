from leaseway.errors import Missing
from leaseway.recording.fields import address


def scope_for(recording, key):
    if key not in recording.scopes:
        raise Missing(f'未找到作用域 {key}')
    return recording.scopes[key]


def active(run, key):
    scope = scope_for(run.recording, key)
    return [{'ip': str(ip), **claim.as_dict(), 'reserved': scope.reserved.get(ip)}
            for ip, claim in sorted(run.registry.claims[key].items())]


def address_history(run, key, ip):
    if isinstance(ip, str):
        ip = address(ip, '查询地址')
    scope = scope_for(run.recording, key)
    if ip not in scope.network:
        raise Missing(f'{ip} 不属于 {key}')
    claim = run.registry.get(key, ip)
    ip_text = str(ip)
    sources = [entry.as_dict() for entry in run.recording.seed
               if entry.scope == key and entry.ip == ip_text]
    return {'scope': key, 'ip': ip_text, 'eligible': scope.eligible(ip),
            'reserved': scope.reserved.get(ip), 'current': claim.as_dict() if claim else None,
            'seed_sources': sources,
            'migration': run.recording.migration,
            'transitions': [row.as_dict() for row in run.registry.journal
                            if row.scope == key and row.ip == ip_text]}
