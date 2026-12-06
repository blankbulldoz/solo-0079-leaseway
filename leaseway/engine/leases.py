from dataclasses import dataclass


@dataclass(frozen=True)
class Claim:
    state: str
    client: str
    until: int
    event: str

    def as_dict(self):
        return {'state': self.state, 'client': self.client, 'until': self.until, 'event': self.event}


@dataclass(frozen=True)
class Transition:
    tick: int
    scope: str
    ip: str
    before: Claim | None
    after: Claim | None
    cause: str
    event: str

    def as_dict(self):
        return {'tick': self.tick, 'scope': self.scope, 'ip': self.ip,
                'before': self.before.as_dict() if self.before else None,
                'after': self.after.as_dict() if self.after else None,
                'cause': self.cause, 'event': self.event}
