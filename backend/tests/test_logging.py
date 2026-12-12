import logging

from ledgerlens.core.logging import configure_logging


def test_uvicorn_loggers_follow_configured_level() -> None:
    # uvicorn configures its own loggers at INFO before the app is imported.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).setLevel(logging.INFO)

    configure_logging("ERROR", json_output=False)

    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        assert not logging.getLogger(name).isEnabledFor(logging.INFO), name
    assert logging.getLogger("uvicorn.access").isEnabledFor(logging.ERROR)
