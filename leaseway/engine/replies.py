from dataclasses import dataclass


@dataclass(frozen=True)
class Decision:
    event: object
    scope: str | None
    reply: str | None
    ip: str | None
    reason: str
    until: int | None = None
    lease_effect: str | None = None

    def as_dict(self):
        return {'event': self.event.as_dict(), 'scope': self.scope, 'reply': self.reply,
                'ip': self.ip, 'reason': self.reason, 'until': self.until,
                'lease_effect': self.lease_effect}

    def effect(self):
        return self.scope, self.reply, self.ip, self.until, self.lease_effect
