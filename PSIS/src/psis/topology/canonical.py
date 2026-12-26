"""Canonical UTF-8 JSON encoder and digest helpers for PSIS 2.0."""

from __future__ import annotations

from decimal import Decimal
from hashlib import sha256
import json
import math
import re
from typing import Any


_SCI_RE = re.compile(r"^([+-]?)([0-9]+)(?:\.([0-9]+))?[eE]([+-]?)0*([0-9]+)$")


def _format_float(value: float) -> str:
    """Format an IEEE 754 float with RFC 8785 / shortest round-trip rules.

    Rules (Spec V0.2 §5):
    - Reject NaN and +/-Infinity.
    - Normalize -0.0 and 0.0 to "0".
    - Integral values in the fixed range (abs < 1e21) emit plain decimal integers.
    - Non-integers use shortest round-trip IEEE 754 decimal representation,
      lowercase 'e', no leading zeros in exponent, no trailing fractional zeros.
    """
    if not math.isfinite(value):
        raise ValueError(f"Non-finite float cannot be canonically encoded: {value!r}")
    if value == 0.0:
        return "0"

    text = repr(value)
    abs_val = abs(value)

    # Fixed decimal representation for [1e-6, 1e21) (RFC 8785 / ES6 Number.toString).
    if 1e-6 <= abs_val < 1e21:
        if "e" not in text and "E" not in text:
            if "." in text:
                integer, frac = text.split(".", 1)
                frac = frac.rstrip("0")
                return integer if not frac else f"{integer}.{frac}"
            return text
        # Convert shortest scientific repr (e.g. 1e-05 or 1e+20) to fixed decimal.
        dec = Decimal(text)
        plain = format(dec, "f")
        if "." in plain:
            integer, frac = plain.split(".", 1)
            frac = frac.rstrip("0")
            return integer if not frac else f"{integer}.{frac}"
        return plain

    # Exponential notation for abs < 1e-6 or abs >= 1e21.
    if "e" not in text and "E" not in text:
        # Should not happen for abs >= 1e21 or abs < 1e-6 in CPython, but normalize safely.
        dec = Decimal(text)
        sign = "-" if value < 0 else ""
        digits = str(abs(dec).normalize())
        if "E" in digits or "e" in digits:
            text = sign + digits.lower()
        else:
            # Convert plain digits to scientific form.
            stripped = digits.lstrip("0").replace(".", "")
            exp = len(digits.split(".")[0]) - 1
            mantissa = stripped[0] + (f".{stripped[1:].rstrip('0')}" if stripped[1:].rstrip("0") else "")
            sign_e = "+" if exp >= 0 else "-"
            return f"{sign}{mantissa}e{sign_e}{abs(exp)}"

    match = _SCI_RE.match(text)
    if not match:
        raise ValueError(f"Unexpected float representation: {text!r}")
    sign, int_part, frac_part, exp_sign, exp_digits = match.groups()
    frac = (frac_part or "").rstrip("0")
    mantissa = int_part if not frac else f"{int_part}.{frac}"
    exp_sign = exp_sign or "+"
    exp_digits = exp_digits or "0"
    return f"{sign}{mantissa}e{exp_sign}{exp_digits}"


def _encode(value: Any, out: list[str]) -> None:
    if value is None:
        out.append("null")
    elif isinstance(value, bool):
        out.append("true" if value else "false")
    elif isinstance(value, int):
        out.append(str(value))
    elif isinstance(value, float):
        out.append(_format_float(value))
    elif isinstance(value, str):
        value.encode("utf-8")  # Reject lone surrogates.
        out.append(json.dumps(value, ensure_ascii=False, allow_nan=False))
    elif isinstance(value, (list, tuple)):
        out.append("[")
        for idx, item in enumerate(value):
            if idx:
                out.append(",")
            _encode(item, out)
        out.append("]")
    elif isinstance(value, dict):
        out.append("{")
        items = []
        for k, v in value.items():
            if not isinstance(k, str):
                raise TypeError(f"JSON object key must be str, got {type(k).__name__}")
            items.append((k.encode("utf-8"), k, v))
        items.sort(key=lambda triple: triple[0])
        for idx, (_, k, v) in enumerate(items):
            if idx:
                out.append(",")
            out.append(json.dumps(k, ensure_ascii=False, allow_nan=False))
            out.append(":")
            _encode(v, out)
        out.append("}")
    else:
        raise TypeError(f"Unsupported type for canonical JSON: {type(value).__name__}")


def canonical_json_bytes(value: Any) -> bytes:
    """Serialize a JSON-compatible Python structure to canonical UTF-8 bytes."""
    parts: list[str] = []
    _encode(value, parts)
    return "".join(parts).encode("utf-8")


def canonical_json_str(value: Any) -> str:
    """Serialize a JSON-compatible Python structure to canonical JSON text."""
    return canonical_json_bytes(value).decode("utf-8")


def canonical_sha256(value: Any) -> str:
    """Compute lowercase 64-hex SHA-256 over canonical UTF-8 JSON bytes."""
    return sha256(canonical_json_bytes(value)).hexdigest()
