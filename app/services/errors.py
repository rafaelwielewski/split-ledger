class BusinessError(Exception):
    """A valid request that the current state does not allow."""


class NotFound(BusinessError):
    pass


class IdempotencyConflict(BusinessError):
    pass
