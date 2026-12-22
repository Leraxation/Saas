import pytest

from app.security.context import mask_ip


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("203.0.113.77", "203.0.113.0/24"),
        ("2001:db8:1:2::9", "2001:db8:1::/48"),
        ("not-an-address", None),
        (None, None),
    ],
)
def test_addresses_are_truncated(settings, address, expected):
    assert mask_ip(settings, address) == expected


def test_addresses_can_be_hashed_instead(settings):
    hashing = settings.model_copy(update={"audit_ip_mode": "hash"})
    masked = mask_ip(hashing, "203.0.113.77")
    assert len(masked) == 64
    assert masked == mask_ip(hashing, "203.0.113.77") != mask_ip(hashing, "203.0.113.78")
