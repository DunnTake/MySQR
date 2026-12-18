"""
QR code matrix construction (ECC level H, mask pattern 2) and plain PNG output.

Input:  QR version (1-40) and final bit string from encode.generate_qr_bits()
Output: square boolean matrix or PNG bytes with quiet zone
"""

import struct
import zlib

import values

# Format info: ECC level H ("10") + mask pattern 2 ("010"), plus 10 BCH check bits
FORMAT_DATA = (0b10 << 3) | 0b010
FORMAT_GENERATOR = 0b10100110111
FORMAT_XOR_MASK = 0b101010000010010

# Version info (v7+): 6 version bits + 12 BCH check bits
VERSION_GENERATOR = 0b1111100100101

DARK = 0
LIGHT = 255
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def quiet_zone(version):
    """Width of the white border around the code, in modules."""
    return 4 + version // 4


def _bch_encode(data, generator):
    """Append BCH check bits over GF(2)."""
    check_bits = generator.bit_length() - 1
    remainder = data << check_bits
    while remainder.bit_length() > check_bits:
        remainder ^= generator << (remainder.bit_length() - generator.bit_length())
    return (data << check_bits) | remainder


class _Grid:
    """Square module grid tracking function patterns separately from data."""

    def __init__(self, size):
        self.size = size
        self.dark = [[False] * size for _ in range(size)]
        self.function = [[False] * size for _ in range(size)]

    def set_function(self, row, col, dark):
        self.dark[row][col] = dark
        self.function[row][col] = True


def _place_finders(grid):
    size = grid.size
    for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):
        for d_row in range(-1, 8):
            for d_col in range(-1, 8):
                row, col = top + d_row, left + d_col
                if not (0 <= row < size and 0 <= col < size):
                    continue
                inside = 0 <= d_row <= 6 and 0 <= d_col <= 6
                distance = max(abs(d_row - 3), abs(d_col - 3))
                grid.set_function(row, col, inside and distance != 2)


def _place_alignment(grid, version):
    if version < 2:
        return
    centers = values.alignment[version]
    last = len(centers) - 1
    for i, row in enumerate(centers):
        for j, col in enumerate(centers):
            if (i, j) in ((0, 0), (0, last), (last, 0)):
                continue
            for d_row in range(-2, 3):
                for d_col in range(-2, 3):
                    dark = max(abs(d_row), abs(d_col)) != 1
                    grid.set_function(row + d_row, col + d_col, dark)


def _place_timing(grid):
    for i in range(8, grid.size - 8):
        grid.set_function(6, i, i % 2 == 0)
        grid.set_function(i, 6, i % 2 == 0)


def _place_format_info(grid):
    bits = _bch_encode(FORMAT_DATA, FORMAT_GENERATOR) ^ FORMAT_XOR_MASK
    size = grid.size

    def bit(i):
        return (bits >> i) & 1 == 1

    for i in range(6):
        grid.set_function(i, 8, bit(i))
    grid.set_function(7, 8, bit(6))
    grid.set_function(8, 8, bit(7))
    grid.set_function(8, 7, bit(8))
    for i in range(9, 15):
        grid.set_function(8, 14 - i, bit(i))

    for i in range(8):
        grid.set_function(8, size - 1 - i, bit(i))
    for i in range(8, 15):
        grid.set_function(size - 15 + i, 8, bit(i))


def _place_version_info(grid, version):
    if version < 7:
        return
    bits = _bch_encode(version, VERSION_GENERATOR)
    for i in range(18):
        dark = (bits >> i) & 1 == 1
        near = grid.size - 11 + i % 3
        far = i // 3
        grid.set_function(far, near, dark)
        grid.set_function(near, far, dark)


def _data_positions(grid):
    size = grid.size
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for row in rows:
            for current in (col, col - 1):
                if not grid.function[row][current]:
                    yield row, current
        upward = not upward
        col -= 2


def build_matrix(version, bits):
    """Build the QR boolean matrix (True = dark) without quiet zone."""
    if not 1 <= version <= 40:
        raise ValueError(f"Invalid QR version: {version}")

    grid = _Grid(17 + 4 * version)
    _place_finders(grid)
    _place_alignment(grid, version)
    _place_timing(grid)
    grid.set_function(grid.size - 8, 8, True)
    _place_format_info(grid)
    _place_version_info(grid, version)

    positions = list(_data_positions(grid))
    if len(positions) != len(bits):
        raise ValueError(
            f"Version {version} holds {len(positions)} bits, but {len(bits)} were given"
        )

    for (row, col), bit in zip(positions, bits):
        masked = col % 3 == 0  # mask pattern 2
        grid.dark[row][col] = (bit == "1") != masked

    return grid.dark


def _png_chunk(kind, body):
    crc = zlib.crc32(kind + body) & 0xFFFFFFFF
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)


def render_png(version, bits, fit, min_scale=1):
    """Render a plain 8-bit grayscale PNG with integer module scaling."""
    matrix = build_matrix(version, bits)
    quiet = quiet_zone(version)
    full = len(matrix) + 2 * quiet
    scale = max(min_scale, fit // full)
    side = full * scale

    margin = bytes([LIGHT]) * (quiet * scale)
    blank_row = bytes([LIGHT]) * side
    cells = {True: bytes([DARK]) * scale, False: bytes([LIGHT]) * scale}

    rows = [blank_row] * (quiet * scale)
    for module_row in matrix:
        line = margin + b"".join(cells[module] for module in module_row) + margin
        rows.extend([line] * scale)
    rows.extend([blank_row] * (quiet * scale))

    header = struct.pack(">IIBBBBB", side, side, 8, 0, 0, 0, 0)
    raw = b"".join(b"\x00" + row for row in rows)
    return (
        PNG_SIGNATURE
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(raw, 9))
        + _png_chunk(b"IEND", b"")
    )