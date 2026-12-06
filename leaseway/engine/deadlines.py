from itertools import count
import heapq


class Deadlines:
    def __init__(self):
        self.entries = []
        self.serial = count()

    def schedule(self, scope, ip, claim):
        heapq.heappush(self.entries, (claim.until, next(self.serial), scope, ip, claim))

    def next_tick(self):
        return self.entries[0][0] if self.entries else None

    def through(self, tick):
        while self.entries and self.entries[0][0] <= tick:
            yield heapq.heappop(self.entries)
