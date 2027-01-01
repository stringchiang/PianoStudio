"""Pure-Python zero-dependency ISO/IEC 18004 QR Code (Byte Mode, ECC-M, Versions 1-6) SVG generator."""
from __future__ import annotations

import re

MAX_QR_UTF8_BYTES = 106
_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_NAMED_COLOR_RE = re.compile(r"^[a-zA-Z]{3,20}$")


def _validate_svg_color(color: str, name: str) -> str:
    if not isinstance(color, str):
        raise ValueError(f"Invalid {name}: {color!r}")
    val = color.strip()
    if _HEX_COLOR_RE.fullmatch(val) or _NAMED_COLOR_RE.fullmatch(val):
        return val
    raise ValueError(f"Invalid {name}: {color!r}")


_VERSIONS = (
    {"byte_cap": 14, "num_blocks": 1, "data_per_block": 16, "ecc_per_block": 10, "align": ()},
    {"byte_cap": 26, "num_blocks": 1, "data_per_block": 28, "ecc_per_block": 16, "align": (6, 18)},
    {"byte_cap": 42, "num_blocks": 1, "data_per_block": 44, "ecc_per_block": 26, "align": (6, 22)},
    {"byte_cap": 62, "num_blocks": 2, "data_per_block": 32, "ecc_per_block": 18, "align": (6, 26)},
    {"byte_cap": 84, "num_blocks": 2, "data_per_block": 43, "ecc_per_block": 24, "align": (6, 30)},
    {"byte_cap": 106, "num_blocks": 4, "data_per_block": 27, "ecc_per_block": 16, "align": (6, 34)},
)


def _make_gf_tables() -> tuple[list[int], list[int]]:
    exp = [0] * 512
    log = [0] * 256
    value = 1
    for power in range(255):
        exp[power] = value
        log[value] = power
        value <<= 1
        if value & 0x100:
            value ^= 0x11D
    for power in range(255, 512):
        exp[power] = exp[power - 255]
    return exp, log


_GF_EXP, _GF_LOG = _make_gf_tables()


def _gf_multiply(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    generator = [1]
    for power in range(degree):
        root = _GF_EXP[power]
        product = [0] * (len(generator) + 1)
        for index, coefficient in enumerate(generator):
            product[index] ^= coefficient
            product[index + 1] ^= _gf_multiply(coefficient, root)
        generator = product
    return generator


def _rs_ecc(data: list[int], degree: int) -> list[int]:
    generator = _rs_generator(degree)
    work = list(data) + [0] * degree
    for index in range(len(data)):
        coefficient = work[index]
        if coefficient:
            for offset in range(1, len(generator)):
                work[index + offset] ^= _gf_multiply(generator[offset], coefficient)
    return work[-degree:]


def _append_byte(bits: list[int], byte: int) -> None:
    bits.extend((byte >> shift) & 1 for shift in range(7, -1, -1))


def _make_codewords(raw: bytes, version: dict) -> list[int]:
    block_count = version["num_blocks"]
    data_per_block = version["data_per_block"]
    ecc_per_block = version["ecc_per_block"]
    total_data_cw = block_count * data_per_block
    total_bits = total_data_cw * 8

    bits: list[int] = [0, 1, 0, 0]
    bits.extend((len(raw) >> shift) & 1 for shift in range(7, -1, -1))
    for byte in raw:
        _append_byte(bits, byte)

    terminator_length = min(4, total_bits - len(bits))
    bits.extend([0] * terminator_length)
    while len(bits) % 8:
        bits.append(0)

    data = [
        sum(bits[index + offset] << (7 - offset) for offset in range(8))
        for index in range(0, len(bits), 8)
    ]
    pad_byte = 0xEC
    while len(data) < total_data_cw:
        data.append(pad_byte)
        pad_byte = 0x11 if pad_byte == 0xEC else 0xEC

    data_blocks = [
        data[index * data_per_block : (index + 1) * data_per_block]
        for index in range(block_count)
    ]
    ecc_blocks = [_rs_ecc(block, ecc_per_block) for block in data_blocks]

    codewords: list[int] = []
    for index in range(data_per_block):
        for block in data_blocks:
            codewords.append(block[index])
    for index in range(ecc_per_block):
        for block in ecc_blocks:
            codewords.append(block[index])
    return codewords


def _set_function(
    modules: list[list[bool]],
    function: list[list[bool]],
    row: int,
    col: int,
    value: bool,
) -> None:
    modules[row][col] = bool(value)
    function[row][col] = True


def _base_matrix(version_number: int, codewords: list[int]) -> tuple[list[list[bool]], list[list[bool]]]:
    size = 17 + 4 * version_number
    version = _VERSIONS[version_number - 1]
    modules: list[list[bool]] = [[False] * size for _ in range(size)]
    function: list[list[bool]] = [[False] * size for _ in range(size)]

    # Finder patterns and their one-module light separators.
    for row_origin, col_origin in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                row = row_origin + dr
                col = col_origin + dc
                if not (0 <= row < size and 0 <= col < size):
                    continue
                in_finder = 0 <= dr <= 6 and 0 <= dc <= 6
                dark = (
                    dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)
                ) if in_finder else False
                _set_function(modules, function, row, col, dark)

    # Dark module.
    _set_function(modules, function, 4 * version_number + 9, 8, True)

    # Timing patterns, between the finder/separator areas.
    for index in range(8, size - 8):
        dark = index % 2 == 0
        if not function[6][index]:
            _set_function(modules, function, 6, index, dark)
        if not function[index][6]:
            _set_function(modules, function, index, 6, dark)

    # Lower-right alignment pattern used by Versions 2-6.
    if version["align"]:
        center = version["align"][1]
        for dr in range(-2, 3):
            for dc in range(-2, 3):
                distance = max(abs(dr), abs(dc))
                _set_function(modules, function, center + dr, center + dc, distance != 1)

    # Reserve both copies of the Format Information.
    primary_format = (
        [(8, col) for col in range(6)]
        + [(8, 7), (8, 8), (7, 8)]
        + [(row, 8) for row in range(5, -1, -1)]
    )
    secondary_format = (
        [(row, 8) for row in range(size - 1, size - 8, -1)]
        + [(8, col) for col in range(size - 8, size)]
    )
    for row, col in primary_format + secondary_format:
        _set_function(modules, function, row, col, False)

    # Interleaved data bits, followed by zero remainder bits.
    data_bits: list[int] = []
    for byte in codewords:
        _append_byte(data_bits, byte)
    bit_index = 0

    right = size - 1
    upward = True
    while right > 0:
        if right == 6:
            right -= 1
        for vertical in range(size):
            row = size - 1 - vertical if upward else vertical
            for col in (right, right - 1):
                if function[row][col]:
                    continue
                if bit_index < len(data_bits):
                    modules[row][col] = bool(data_bits[bit_index])
                    bit_index += 1
                else:
                    modules[row][col] = False
        right -= 2
        upward = not upward

    return modules, function


def _mask_applies(mask_id: int, row: int, col: int) -> bool:
    if mask_id == 0:
        return (row + col) % 2 == 0
    if mask_id == 1:
        return row % 2 == 0
    if mask_id == 2:
        return col % 3 == 0
    if mask_id == 3:
        return (row + col) % 3 == 0
    if mask_id == 4:
        return (row // 2 + col // 3) % 2 == 0
    if mask_id == 5:
        return (row * col) % 2 + (row * col) % 3 == 0
    if mask_id == 6:
        return ((row * col) % 2 + (row * col) % 3) % 2 == 0
    return ((row + col) % 2 + (row * col) % 3) % 2 == 0


def _format_info(mask_id: int) -> int:
    value = mask_id  # ECC Level M indicator 0b00, followed by 3-bit mask ID.
    remainder = value << 10
    generator = 0x537
    while remainder.bit_length() >= generator.bit_length():
        remainder ^= generator << (remainder.bit_length() - generator.bit_length())
    return ((value << 10) | remainder) ^ 0x5412


def _write_format_info(modules: list[list[bool]], size: int, mask_id: int) -> None:
    format_value = _format_info(mask_id)
    bits = [(format_value >> shift) & 1 for shift in range(14, -1, -1)]

    primary = (
        [(8, col) for col in range(6)]
        + [(8, 7), (8, 8), (7, 8)]
        + [(row, 8) for row in range(5, -1, -1)]
    )
    secondary = (
        [(row, 8) for row in range(size - 1, size - 8, -1)]
        + [(8, col) for col in range(size - 8, size)]
    )
    for (row, col), bit in zip(primary, bits):
        modules[row][col] = bool(bit)
    for (row, col), bit in zip(secondary, bits):
        modules[row][col] = bool(bit)


def _line_penalty(line: list[bool]) -> int:
    penalty = 0

    # Rule 1: runs of five or more equal modules.
    run_color = line[0]
    run_length = 1
    for value in line[1:]:
        if value == run_color:
            run_length += 1
        else:
            if run_length >= 5:
                penalty += 3 + run_length - 5
            run_color = value
            run_length = 1
    if run_length >= 5:
        penalty += 3 + run_length - 5

    # Rule 3: 1:1:3:1:1 finder-like patterns preceded or followed by 4 light modules.
    p1 = (True, False, True, True, True, False, True, False, False, False, False)
    p2 = (False, False, False, False, True, False, True, True, True, False, True)
    for start in range(len(line) - 10):
        window = tuple(line[start : start + 11])
        if window == p1 or window == p2:
            penalty += 40

    return penalty


def _penalty_score(modules: list[list[bool]]) -> int:
    size = len(modules)
    penalty = 0

    for row in modules:
        penalty += _line_penalty(row)
    for col in range(size):
        penalty += _line_penalty([modules[row][col] for row in range(size)])

    # Rule 2: each all-dark or all-light 2x2 block.
    for row in range(size - 1):
        for col in range(size - 1):
            value = modules[row][col]
            if (
                modules[row][col + 1] == value
                and modules[row + 1][col] == value
                and modules[row + 1][col + 1] == value
            ):
                penalty += 3

    # Rule 4: deviation from 50% dark/light balance.
    dark_count = sum(sum(row) for row in modules)
    total_count = size * size
    percent = dark_count * 100 // total_count
    lower = (percent // 5) * 5
    upper = lower + 5
    penalty += min(abs(lower - 50), abs(upper - 50)) // 5 * 10

    return penalty


def encode_qr_matrix(text: str) -> list[list[bool]]:
    """Encode UTF-8 text (1..106 bytes) into an ISO/IEC 18004 Byte Mode ECC-M QR matrix."""
    if not isinstance(text, str) or not text:
        raise ValueError("QR code text must be non-empty")
    raw = text.encode("utf-8")
    if len(raw) > MAX_QR_UTF8_BYTES:
        raise ValueError(f"QR text too long ({len(raw)} bytes > {MAX_QR_UTF8_BYTES})")

    version_number = next(
        index
        for index, version in enumerate(_VERSIONS, start=1)
        if version["byte_cap"] >= len(raw)
    )
    codewords = _make_codewords(raw, _VERSIONS[version_number - 1])
    base, function = _base_matrix(version_number, codewords)
    size = len(base)

    best_matrix: list[list[bool]] | None = None
    best_score: int | None = None
    for mask_id in range(8):
        candidate = [row[:] for row in base]
        for row in range(size):
            for col in range(size):
                if not function[row][col] and _mask_applies(mask_id, row, col):
                    candidate[row][col] = not candidate[row][col]
        _write_format_info(candidate, size, mask_id)
        score = _penalty_score(candidate)
        if best_score is None or score < best_score:
            best_score = score
            best_matrix = candidate

    assert best_matrix is not None
    return best_matrix


def render_qr_svg(
    text: str,
    *,
    quiet_zone: int = 4,
    dark_color: str = "#0f172a",
    light_color: str = "#ffffff",
) -> str:
    """Render a crisp single-path SVG QR Code with quiet zone."""
    dark_color = _validate_svg_color(dark_color, "dark_color")
    light_color = _validate_svg_color(light_color, "light_color")
    mat = encode_qr_matrix(text)
    if not isinstance(quiet_zone, int) or isinstance(quiet_zone, bool) or quiet_zone < 0:
        raise ValueError("quiet_zone must be a non-negative integer")

    n = len(mat)
    total = n + 2 * quiet_zone
    path_parts: list[str] = []

    for row in range(n):
        col = 0
        while col < n:
            if not mat[row][col]:
                col += 1
                continue
            run_start = col
            col += 1
            while col < n and mat[row][col]:
                col += 1
            run_length = col - run_start
            x = run_start + quiet_zone
            y = row + quiet_zone
            path_parts.append(f"M{x} {y}h{run_length}v1h-{run_length}z")

    path_data = "".join(path_parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
        f'shape-rendering="crispEdges" role="img" aria-label="QR Code">'
        f'<rect width="{total}" height="{total}" fill="{light_color}"/>'
        f'<path fill="{dark_color}" d="{path_data}"/>'
        f"</svg>"
    )
