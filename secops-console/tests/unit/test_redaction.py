import logging

import pytest

from app.security.redaction import RedactionFilter, redact

SENTINEL = "S3ntinel-Value-9"


@pytest.mark.parametrize(
    "text",
    [
        f"password={SENTINEL}",
        f"new_password: {SENTINEL}",
        f'{{"password": "{SENTINEL} with spaces"}}',
        f"{{'csrf_token': '{SENTINEL}'}}",
        f"Authorization: Bearer {SENTINEL}",
        f"Cookie: a=1; secops_session={SENTINEL}",
        f"mfa_secret={SENTINEL}&x=1",
        f"session_id={SENTINEL}",
        f"api-key={SENTINEL}",
        f"$argon2id$v=19$m=65536${SENTINEL}",
        f"seen sos_{SENTINEL}abcdef",
        f"seen sot_{SENTINEL}abcdef",
    ],
)
def test_secrets_are_removed(text):
    assert SENTINEL not in redact(text)


def test_ordinary_text_is_unchanged():
    text = "GET /assets/12 200 14ms asset.create"
    assert redact(text) == text


def test_filter_covers_arguments_and_tracebacks(caplog):
    record_filter = RedactionFilter()
    caplog.handler.addFilter(record_filter)
    try:
        raise ValueError(f"password={SENTINEL}")
    except ValueError:
        logging.getLogger("t").exception("failed with token=%s", SENTINEL)
    finally:
        caplog.handler.removeFilter(record_filter)
    assert "failed with" in caplog.text
    assert SENTINEL not in caplog.text
