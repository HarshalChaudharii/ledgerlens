"""The one error type the demo services raise for a refused request or a failed job step.

``code`` is stable: the API maps it to an HTTP status and an RFC 9457 problem, and a failed
job stores it as its ``error_code``. ``detail`` is shown to the user, so it never holds a
secret, a path or an exception's internal text."""


class DemoError(Exception):
    def __init__(self, code: str, detail: str, *, job_id: int | None = None) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.job_id = job_id
