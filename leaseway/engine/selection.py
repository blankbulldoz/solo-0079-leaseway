def offer_address(scope, registry, client):
    owned = registry.owned(scope.key, client)
    if owned is not None:
        return owned, 'existing'
    reserved = scope.reservation_for(client)
    if reserved is not None:
        if registry.get(scope.key, reserved) is None:
            return reserved, 'reservation'
        return None, 'reservation_unavailable'
    for ip in scope.addresses():
        if ip not in scope.reserved and registry.get(scope.key, ip) is None:
            return ip, 'dynamic'
    return None, 'exhausted'
