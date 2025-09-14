class QueueError(Exception):
    code = "queue_error"

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.code)


class QueueClosed(QueueError):
    code = "queue_closed"


class CounterBusy(QueueError):
    code = "counter_busy"


class NoActiveTicket(QueueError):
    code = "no_active_ticket"


class InvalidTransition(QueueError):
    code = "invalid_transition"


class CounterNotOpen(QueueError):
    code = "counter_not_open"


class SimulatedCounter(QueueError):
    """The demo simulator drives this counter; take it over first."""

    code = "simulated_counter"


class NotFound(QueueError):
    code = "not_found"


class Conflict(QueueError):
    """A concurrent change kept invalidating the operation; the client should retry."""

    code = "conflict"

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message)
        if message:
            self.code = message
