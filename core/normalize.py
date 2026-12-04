"""Turn messy input into canonical indicators, and defang output.

Pure string handling: nothing here resolves, fetches or looks anything up.
"""
import ipaddress
import re
from typing import Optional

from core.models import Indicator

_DOMAIN_RE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$")
_UPI_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*@[a-z][a-z0-9]*$")
_CHANNEL_RE = re.compile(r"^@[a-z0-9_]{3,}$")
_PHONE_CHARS_RE = re.compile(r"^\+?[\d\s()-]+$")


def _refang(text: str) -> str:
    text = text.strip().replace("[.]", ".").replace("(.)", ".")
    return re.sub(r"^hxxp", "http", text, flags=re.IGNORECASE)


def _domain(value: str) -> str:
    v = _refang(value).lower()
    v = re.sub(r"^[a-z][a-z0-9+.-]*://", "", v)
    v = re.split(r"[/?#]", v, maxsplit=1)[0]
    v = v.rsplit("@", 1)[-1].split(":", 1)[0].rstrip(".")
    if v.startswith("www."):
        v = v[4:]
    if not _DOMAIN_RE.match(v):
        raise ValueError(f"not a domain: {value!r}")
    return v


def _upi(value: str) -> str:
    v = value.strip().lower()
    if not _UPI_RE.match(v):
        raise ValueError(f"not a UPI ID: {value!r}")
    return v


def _phone(value: str) -> str:
    v = value.strip()
    if not _PHONE_CHARS_RE.match(v):
        raise ValueError(f"not a phone number: {value!r}")
    digits = re.sub(r"\D", "", v)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 10:
        raise ValueError(f"not a 10-digit phone number: {value!r}")
    return digits


def _channel(value: str) -> str:
    v = value.strip().lower()
    if not v.startswith("@"):
        v = "@" + v
    if not _CHANNEL_RE.match(v):
        raise ValueError(f"not a channel handle: {value!r}")
    return v


def _ip(value: str) -> str:
    return str(ipaddress.ip_address(_refang(value)))


def _token(value: str) -> str:
    v = value.strip().lower()
    if not v or any(c.isspace() for c in v):
        raise ValueError(f"not a valid identifier: {value!r}")
    return v


def _upper_token(value: str) -> str:
    return _token(value).upper()


_NORMALIZERS = {
    "domain": _domain,
    "nameserver": _domain,
    "upi": _upi,
    "phone": _phone,
    "channel": _channel,
    "ip": _ip,
    "tracking_id": _upper_token,
    "sender_id": _upper_token,
    "asn": _upper_token,
    "cert": _token,
    "kit": _token,
}


def normalize(indicator_type: str, value: str) -> Indicator:
    if indicator_type not in _NORMALIZERS:
        raise ValueError(f"unknown indicator type: {indicator_type!r}")
    return Indicator(indicator_type, _NORMALIZERS[indicator_type](value))


def _try(indicator_type: str, value: str) -> Optional[Indicator]:
    try:
        return normalize(indicator_type, value)
    except ValueError:
        return None


def parse_seed(text: str) -> Indicator:
    """Guess the type of an analyst's seed. `type:value` forces the type."""
    text = text.strip()
    prefix, sep, rest = text.partition(":")
    if sep and prefix.lower() in _NORMALIZERS:
        return normalize(prefix.lower(), rest)

    if text.startswith("@"):
        order = ("channel",)
    elif "://" in text:
        order = ("domain",)
    else:
        order = ("ip", "upi", "phone", "domain")

    for indicator_type in order:
        found = _try(indicator_type, text)
        if found:
            return found
    raise ValueError(
        f"cannot tell what {text!r} is; use type:value, e.g. kit:abc123"
    )


def defang(indicator: Indicator) -> str:
    """Make links and addresses unclickable in anything we show."""
    if indicator.type in ("domain", "nameserver", "ip"):
        return indicator.value.replace(".", "[.]")
    return indicator.value