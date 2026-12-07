from collections import Counter

from leaseway.engine.deadlines import Deadlines
from leaseway.engine.leases import Transition


class LeaseRegistry:
    def __init__(self, scopes):
        self.scopes = scopes
        self.claims = {key: {} for key in scopes}
        self.owners = {key: {} for key in scopes}
        self.counts = {key: Counter() for key in scopes}
        self.deadlines = Deadlines()
        self.journal = []

    def get(self, scope, ip):
        return self.claims[scope].get(ip)

    def owned(self, scope, client):
        return self.owners[scope].get(client)

    def put(self, tick, scope, ip, claim, cause, event):
        before = self.get(scope, ip)
        if before is not None:
            self.counts[scope][before.state] -= 1
            if before.state != 'held':
                self.owners[scope].pop(before.client)
        if claim is None:
            self.claims[scope].pop(ip, None)
        else:
            self.claims[scope][ip] = claim
            self.counts[scope][claim.state] += 1
            if claim.state != 'held':
                self.owners[scope][claim.client] = ip
            self.deadlines.schedule(scope, ip, claim)
        self.journal.append(Transition(tick, scope, str(ip), before, claim, cause, event))

    def expire(self, tick):
        for until, _, scope, ip, claim in self.deadlines.through(tick):
            if self.get(scope, ip) is claim:
                self.put(until, scope, ip, None, 'timeout', claim.event)
