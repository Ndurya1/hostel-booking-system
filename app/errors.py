"""Domain errors. main.py turns these into clean JSON responses."""


class DomainError(Exception):
    status_code = 400

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


class NotFoundError(DomainError):
    status_code = 404


class ValidationFailed(DomainError):
    status_code = 400


class NoAvailabilityError(DomainError):
    status_code = 409


class PaymentInitiationError(DomainError):
    status_code = 502
