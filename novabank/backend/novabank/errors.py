"""Domain error hierarchy. Each error carries a stable machine code and an HTTP status hint,
so the API layer can translate errors in exactly one place."""


class DomainError(Exception):
    code = "domain_error"
    http_status = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ValidationError(DomainError):
    code = "validation_error"


class AuthenticationError(DomainError):
    code = "authentication_failed"
    http_status = 401


class PermissionDenied(DomainError):
    code = "forbidden"
    http_status = 403


class NotFound(DomainError):
    code = "not_found"
    http_status = 404


class Conflict(DomainError):
    code = "conflict"
    http_status = 409


class PolicyViolation(DomainError):
    """A business rule refused the operation (limits, eligibility, funds...)."""

    code = "policy_violation"
    http_status = 422


class InsufficientFunds(PolicyViolation):
    code = "insufficient_funds"


class UploadRejected(ValidationError):
    code = "upload_rejected"


class RateLimited(DomainError):
    code = "rate_limited"
    http_status = 429


class ServiceUnavailable(DomainError):
    code = "service_unavailable"
    http_status = 503
