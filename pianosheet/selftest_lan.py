"""Self-tests for pure-Python ISO/IEC 18004 QR SVG encoder and single-IP read-only LAN transfer server."""
from __future__ import annotations

import hashlib
import unittest

# ISO/IEC 18004 Table 9 parameters for Versions 1..6, ECC Level M
_V_M_SPEC = {
    1: (21, [], 1, 16, 10),
    2: (25, [6, 18], 1, 28, 16),
    3: (29, [6, 22], 1, 44, 26),
    4: (33, [6, 26], 2, 32, 18),
    5: (37, [6, 30], 2, 43, 24),
    6: (41, [6, 34], 4, 27, 16),
}

# Precomputed GF(256) log/exp tables for primitive polynomial 0x11D
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_syndromes_ok(block: list[int], ecc_len: int) -> bool:
    """Verify Reed-Solomon codeword polynomial evaluates to 0 at alpha^0 .. alpha^(ecc_len-1)."""
    for i in range(ecc_len):
        val = 0
        alpha_i = _GF_EXP[i]
        for coeff in block:
            val = _gf_mul(val, alpha_i) ^ coeff
        if val != 0:
            return False
    return True


def _decode_qr_v1_6_m(matrix: list[list[bool]]) -> tuple[int, int, str]:
    """Independent ISO/IEC 18004 V1-V6 ECC-M decoder verifying structure, BCH format, mask, RS syndromes, and payload."""
    size = len(matrix)
    assert size in {21, 25, 29, 33, 37, 41}, f"Unexpected QR size: {size}"
    for row in matrix:
        assert len(row) == size

    version = (size - 17) // 4
    exp_size, align_centers, num_blocks, data_per_block, ecc_per_block = _V_M_SPEC[version]
    assert size == exp_size

    # 1. Verify 3 Finder Patterns + Separators
    def check_finder(r0: int, c0: int) -> None:
        for dr in range(7):
            for dc in range(7):
                expected = (
                    dr in (0, 6)
                    or dc in (0, 6)
                    or (2 <= dr <= 4 and 2 <= dc <= 4)
                )
                assert matrix[r0 + dr][c0 + dc] is expected, f"Finder mismatch at ({r0+dr},{c0+dc})"

    check_finder(0, 0)
    check_finder(0, size - 7)
    check_finder(size - 7, 0)

    # 2. Verify Timing Patterns
    for i in range(8, size - 8):
        expected = (i % 2 == 0)
        assert matrix[6][i] is expected, f"H-timing mismatch at (6,{i})"
        assert matrix[i][6] is expected, f"V-timing mismatch at ({i},6)"

    # 3. Verify Dark Module at (4*version + 9, 8)
    assert matrix[4 * version + 9][8] is True, "Dark module missing"

    # 4. Verify Alignment Pattern (V2..V6 have single center at (align_centers[1], align_centers[1]))
    if len(align_centers) == 2:
        ar = ac = align_centers[1]
        for dr in range(-2, 3):
            for dc in range(-2, 3):
                expected = max(abs(dr), abs(dc)) != 1
                assert matrix[ar + dr][ac + dc] is expected, f"Alignment mismatch at ({ar+dr},{ac+dc})"

    # 5. Read Format Info from primary (around top-left) and secondary locations, verify BCH(15,5)
    fmt1_coords = [
        (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
        (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
    ]
    fmt2_coords = [
        (size - 1, 8), (size - 2, 8), (size - 3, 8), (size - 4, 8),
        (size - 5, 8), (size - 6, 8), (size - 7, 8),
        (8, size - 8), (8, size - 7), (8, size - 6), (8, size - 5),
        (8, size - 4), (8, size - 3), (8, size - 2), (8, size - 1),
    ]
    raw1 = 0
    for r, c in fmt1_coords:
        raw1 = (raw1 << 1) | (1 if matrix[r][c] else 0)
    raw2 = 0
    for r, c in fmt2_coords:
        raw2 = (raw2 << 1) | (1 if matrix[r][c] else 0)
    assert raw1 == raw2, f"Format info mismatch: {raw1:015b} != {raw2:015b}"

    unmasked_fmt = raw1 ^ 0x5412
    data5 = (unmasked_fmt >> 10) & 0x1F
    # Recompute BCH(15,5) remainder with generator 0x537
    rem = data5 << 10
    for bit in range(14, 9, -1):
        if rem & (1 << bit):
            rem ^= 0x537 << (bit - 10)
    assert ((data5 << 10) | rem) == unmasked_fmt, f"Invalid BCH format bits: {unmasked_fmt:015b}"

    ecc_bits = (data5 >> 3) & 0x3
    mask_id = data5 & 0x7
    assert ecc_bits == 0b00, f"Expected ECC Level M (00), got {ecc_bits:02b}"

    # 6. Build function-module mask
    is_func = [[False] * size for _ in range(size)]
    for r in range(9):
        for c in range(9):
            is_func[r][c] = True
    for r in range(9):
        for c in range(size - 8, size):
            is_func[r][c] = True
    for r in range(size - 8, size):
        for c in range(9):
            is_func[r][c] = True
    for i in range(size):
        is_func[6][i] = True
        is_func[i][6] = True
    if len(align_centers) == 2:
        ar = ac = align_centers[1]
        for dr in range(-2, 3):
            for dc in range(-2, 3):
                is_func[ar + dr][ac + dc] = True

    mask_fns = [
        lambda r, c: (r + c) % 2 == 0,
        lambda r, c: r % 2 == 0,
        lambda r, c: c % 3 == 0,
        lambda r, c: (r + c) % 3 == 0,
        lambda r, c: ((r // 2) + (c // 3)) % 2 == 0,
        lambda r, c: ((r * c) % 2) + ((r * c) % 3) == 0,
        lambda r, c: (((r * c) % 2) + ((r * c) % 3)) % 2 == 0,
        lambda r, c: (((r + c) % 2) + ((r * c) % 3)) % 2 == 0,
    ]
    mfn = mask_fns[mask_id]

    # 7. Read zig-zag data bits
    bits: list[int] = []
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not is_func[r][c]:
                    bit = 1 if matrix[r][c] else 0
                    if mfn(r, c):
                        bit ^= 1
                    bits.append(bit)
        col -= 2
        upward = not upward

    total_cw = num_blocks * (data_per_block + ecc_per_block)
    assert len(bits) >= total_cw * 8
    codewords = [
        int("".join(str(b) for b in bits[i * 8 : (i + 1) * 8]), 2)
        for i in range(total_cw)
    ]

    # 8. De-interleave data and ECC blocks & verify all RS syndromes == 0
    data_cw_total = num_blocks * data_per_block
    data_blocks = [[0] * data_per_block for _ in range(num_blocks)]
    ecc_blocks = [[0] * ecc_per_block for _ in range(num_blocks)]
    idx = 0
    for i in range(data_per_block):
        for b in range(num_blocks):
            data_blocks[b][i] = codewords[idx]
            idx += 1
    for i in range(ecc_per_block):
        for b in range(num_blocks):
            ecc_blocks[b][i] = codewords[idx]
            idx += 1

    for b in range(num_blocks):
        assert _rs_syndromes_ok(data_blocks[b] + ecc_blocks[b], ecc_per_block), (
            f"RS syndrome failed for V{version}-M block {b}"
        )

    # 9. Decode Byte Mode payload
    stream_bits: list[int] = []
    for b in range(num_blocks):
        for cw in data_blocks[b]:
            for shift in range(7, -1, -1):
                stream_bits.append((cw >> shift) & 1)

    mode = int("".join(str(x) for x in stream_bits[0:4]), 2)
    assert mode == 0b0100, f"Expected Byte Mode (0100), got {mode:04b}"
    length = int("".join(str(x) for x in stream_bits[4:12]), 2)
    payload_bytes = bytearray()
    pos = 12
    for _ in range(length):
        payload_bytes.append(int("".join(str(x) for x in stream_bits[pos : pos + 8]), 2))
        pos += 8
    return version, mask_id, payload_bytes.decode("utf-8")


class QrSvgTests(unittest.TestCase):
    def test_v1_v3_v4_v6_roundtrip_and_golden_matrices(self) -> None:
        from pianosheet.qr_svg import encode_qr_matrix, render_qr_svg

        cases = [
            (1, 21, "HI", "b524ec936d3c5bb8"),
            (3, 29, "http://192.168.1.88:7861/s/abc123", "0c5aa43674e37987"),
            (4, 33, "http://192.168.1.88:7861/s/aBcDeFgHiJkLmNoPqRsTuVwX", "2ca82a4df54dc05e"),
            (6, 41, "http://192.168.1.88:7861/s/" + "A" * 73, "7baa524e9237a822"),
        ]
        for exp_ver, exp_size, text, exp_digest in cases:
            mat = encode_qr_matrix(text)
            self.assertEqual(len(mat), exp_size)
            bits = "".join("1" if c else "0" for row in mat for c in row)
            self.assertEqual(hashlib.sha256(bits.encode()).hexdigest()[:16], exp_digest)
            ver, _mask_id, decoded = _decode_qr_v1_6_m(mat)
            self.assertEqual(ver, exp_ver)
            self.assertEqual(decoded, text)

            svg = render_qr_svg(text)
            vb_size = exp_size + 8  # default quiet_zone=4
            self.assertIn(f'viewBox="0 0 {vb_size} {vb_size}"', svg)
            self.assertIn('shape-rendering="crispEdges"', svg)
            self.assertEqual(svg.count("<path "), 1)

    def test_qr_bounds_and_validation(self) -> None:
        from pianosheet.qr_svg import MAX_QR_UTF8_BYTES, encode_qr_matrix

        self.assertEqual(MAX_QR_UTF8_BYTES, 106)
        with self.assertRaises(ValueError):
            encode_qr_matrix("")
        mat_max = encode_qr_matrix("a" * 106)
        self.assertEqual(len(mat_max), 41)
        ver, _mask, dec = _decode_qr_v1_6_m(mat_max)
        self.assertEqual(ver, 6)
        self.assertEqual(dec, "a" * 106)
        with self.assertRaises(ValueError):
            encode_qr_matrix("a" * 107)


def run_self_test() -> int:
    loader = unittest.defaultTestLoader
    suite = unittest.TestSuite()
    suite.addTests(loader.loadTestsFromTestCase(QrSvgTests))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(run_self_test())
