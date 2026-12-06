from __future__ import annotations

from pathlib import Path
import struct

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
ENTRY = struct.Struct("<BBBBHHII")


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    source = repo_root / "assets" / "app" / "milestone_tracker_icon.ico"
    output = Path(__file__).resolve().with_name("launcher_native_compat.ico")

    if not source.exists():
        raise RuntimeError(f"App icon not found: {source}")

    data = source.read_bytes()
    if len(data) < 6:
        raise RuntimeError(f"Invalid ICO file: {source}")

    reserved, icon_type, count = struct.unpack_from("<HHH", data, 0)
    if reserved != 0 or icon_type != 1 or count < 1:
        raise RuntimeError(f"Unsupported ICO header: {source}")

    # Keep PNG-compressed frames when present; otherwise fall back to copying the ICO as-is
    kept: list[tuple[tuple[int, ...], bytes]] = []
    for index in range(count):
        entry_offset = 6 + index * ENTRY.size
        fields = ENTRY.unpack_from(data, entry_offset)
        size = fields[6]
        payload_offset = fields[7]
        payload = data[payload_offset : payload_offset + size]
        if payload.startswith(PNG_SIGNATURE):
            kept.append((fields, payload))

    if not kept:
        output.write_bytes(data)
        print(f"Prepared launcher icon (raw ICO): {output} ({count} frame(s))")
        return 0

    header_size = 6 + len(kept) * ENTRY.size
    chunks = [struct.pack("<HHH", 0, 1, len(kept))]
    payloads: list[bytes] = []
    next_offset = header_size

    for fields, payload in kept:
        width, height, colors, reserved_byte, planes, bit_count, _, _ = fields
        chunks.append(
            ENTRY.pack(
                width,
                height,
                colors,
                reserved_byte,
                planes,
                bit_count,
                len(payload),
                next_offset,
            )
        )
        payloads.append(payload)
        next_offset += len(payload)

    output.write_bytes(b"".join(chunks + payloads))
    print(f"Prepared launcher icon: {output} ({len(kept)} PNG frame(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
