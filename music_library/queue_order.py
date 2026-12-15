"""Queue ordering independent of Qt and catalog presentation."""
import random

class ShuffleOrder:
    def __init__(self, total, current, rng=None):
        if not isinstance(total,int) or not 0 <= current < total:
            raise ValueError("Coda non valida")
        self.rng = rng or random.Random()
        self.total = total
        self.history = [current]
        self.cursor = 0
        self.remaining = [i for i in range(total) if i != current]
        self.rng.shuffle(self.remaining)

    def next(self, repeat=False):
        if self.cursor + 1 < len(self.history):
            self.cursor += 1
            return self.history[self.cursor]
        if not self.remaining:
            if not repeat:
                return None
            self.remaining = list(range(self.total))
            self.rng.shuffle(self.remaining)
            if self.total > 1 and self.remaining[-1] == self.history[-1]:
                self.remaining[-1], self.remaining[0] = self.remaining[0], self.remaining[-1]
            self.history = []
            self.cursor = -1
        self.history.append(self.remaining.pop())
        self.cursor += 1
        return self.history[self.cursor]

    def previous(self):
        if self.cursor <= 0:
            return None
        self.cursor -= 1
        return self.history[self.cursor]
