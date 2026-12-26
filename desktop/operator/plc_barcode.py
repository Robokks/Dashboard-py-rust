"""Request-scoped PLC barcode string configuration and decoding."""
import re

DEFAULTS = {
    "scanner_source": "pc",
    "plc_barcode_address": "",
    "plc_barcode_bytes": 30,
    "plc_barcode_byte_order": "low_first",
}


def uses_plc_barcode(config):
    return config.get("scanner_enabled", True) and config.get("scanner_source", "pc") == "plc"


def validate_source(config):
    if config["scanner_source"] not in ("pc", "plc"):
        raise ValueError("Choose PC scanner or PLC scanner")
    count = config["plc_barcode_bytes"]
    if type(count) is not int or not 1 <= count <= 100:
        raise ValueError("PLC barcode length must be 1–100 bytes")
    if config["plc_barcode_byte_order"] not in ("low_first", "high_first"):
        raise ValueError("Invalid PLC barcode byte order")
    addr = config["plc_barcode_address"]
    if not isinstance(addr, str):
        raise ValueError("Invalid PLC barcode address")
    addr = addr.strip().upper()
    if addr and (not re.fullmatch(r"D[0-9]{1,7}", addr) or int(addr[1:]) + (count + 1)//2 > 1 << 24):
        raise ValueError("Enter a valid D-register start address for the PLC barcode")
    config["plc_barcode_address"] = addr
    if uses_plc_barcode(config):
        if not addr:
            raise ValueError("PLC barcode start address is required")
        if config["scan_order"] != "serial" or not config["combined_timestamp"]:
            raise ValueError("PLC barcode mode requires serial-only capture with combined master log")


def decode_words(words, byte_count, byte_order):
    """Decode packed ASCII, including odd byte counts and zero padding.

    The PLC owns the scan buffer and holds it until the request is acknowledged.
    Leading zeros are significant; padding, CR and LF at the end are not.
    """
    if type(byte_count) is not int or not 1 <= byte_count <= 100 or byte_order not in ("low_first", "high_first"):
        raise ValueError("Invalid PLC barcode string format")
    if not isinstance(words, (tuple,list)) or len(words) != (byte_count+1)//2 or any(type(w) is not int or not 0 <= w <= 65535 for w in words):
        raise ValueError("Invalid PLC barcode block read")
    order = "little" if byte_order == "low_first" else "big"
    data = b"".join(w.to_bytes(2, order) for w in words)[:byte_count]
    # A NUL terminates the ASCII string; the rest of the configured buffer is padding.
    data = data.split(b"\0", 1)[0].strip(b" \r\n")
    if not data:
        raise ValueError("PLC barcode buffer is empty")
    if any(not 32 <= c <= 126 for c in data):
        raise ValueError("PLC barcode contains invalid ASCII; check byte order and address")
    return data.decode("ascii")
