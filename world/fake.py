"""Fictional values only: .example names, documentation IP and ASN ranges,
@examplebank UPI IDs, and 10-digit numbers starting with 5.

Every value is unique unless the caller deliberately reuses it.
"""
import random
from dataclasses import dataclass, field
from datetime import date
from typing import Dict

IP_PREFIXES = ("192.0.2.", "198.51.100.", "203.0.113.")
DOC_ASNS = tuple(f"AS{n}" for n in range(64496, 64512))   # RFC 5398
UPI_SUFFIX = "@examplebank"


@dataclass
class Draft:
    """A record before generate.py shuffles and numbers it."""
    kind: str
    fields: Dict[str, str]
    first_seen: date
    last_seen: date
    page_text: str = ""
    cert_wildcard: bool = False
    decoy: str = ""                # goes into the answer key only
    domain_label: str = field(default="benign")


class Pool:
    def __init__(self, rng: random.Random):
        self.rng = rng
        self._used = set()
        self._ips = [p + str(i) for p in IP_PREFIXES for i in range(1, 255)]
        rng.shuffle(self._ips)

    def _unique(self, make):
        for _ in range(1000):
            value = make()
            if value not in self._used:
                self._used.add(value)
                return value
        raise RuntimeError("ran out of unique fictional values")

    def _hex(self, length: int) -> str:
        return "".join(self.rng.choice("0123456789abcdef") for _ in range(length))

    def ip(self) -> str:
        return self._ips.pop()

    def domain(self, stem: str) -> str:
        return self._unique(
            lambda: f"{stem}-{self.rng.randrange(10, 1000)}.example")

    def upi(self) -> str:
        return self._unique(
            lambda: f"pay.{self.rng.randrange(1000, 100000)}{UPI_SUFFIX}")

    def phone(self) -> str:
        return self._unique(
            lambda: "5" + str(self.rng.randrange(10 ** 9)).zfill(9))

    def cert(self) -> str:
        return self._unique(lambda: "crt" + self._hex(16))

    def kit(self) -> str:
        return self._unique(lambda: "kit" + self._hex(16))

    def tracking_id(self) -> str:
        return self._unique(
            lambda: f"TRK-{self.rng.randrange(10000, 1000000)}")

    def channel(self, stem: str) -> str:
        return self._unique(
            lambda: f"@{stem.replace('-', '_')}_{self.rng.randrange(100, 1000)}")

    def sender_id(self) -> str:
        letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
        return self._unique(
            lambda: "ZZ-" + "".join(self.rng.choice(letters) for _ in range(6)))

    def nameserver(self) -> str:
        return self._unique(
            lambda: f"ns{self.rng.randrange(1, 10)}.dns-{self._hex(4)}.example")