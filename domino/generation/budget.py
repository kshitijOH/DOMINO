from .errors import DiscoveryError, Failure


class Budget:
    def __init__(self):
        self.used = 0

    def charge(self):
        if self.used >= 2:
            raise DiscoveryError(Failure.BUDGET, self.used)
        self.used += 1
