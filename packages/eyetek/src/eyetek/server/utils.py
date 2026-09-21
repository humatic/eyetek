

class EWMA:

    """Exponentially weighted moving average."""

    def __init__(self, alpha):
        if not (0 < alpha < 1):
            raise ValueError('alpha must be between 0 and 1')
        self.alpha = alpha
        self.value = None

    def __call__(self, value):
        self.update(value)
        return self.value

    def update(self, value):
        if self.value is None:
            self.value = value
        else:
            self.value = self.alpha * value + (1 - self.alpha) * self.value
