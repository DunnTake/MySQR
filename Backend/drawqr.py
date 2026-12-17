"""
QR code drawing (ECC level H, mask pattern 2).

Input:  QR version (1-40) and the final bit string from encode.generate_qr_bits()
Output: a PNG image that fits inside any box
"""

import struct
import zlib

import values

# Format information: ECC level H ("10") + mask pattern 2 ("010"), plus 10 BCH check bits
FORMAT_DATA = (0b10 << 3) | 0b010
FORMAT_GENERATOR = 0b10100110111
FORMAT_XOR_MASK = 0b101010000010010

# Version information (version 7 and up): 6 version bits plus 12 BCH check bits
VERSION_GENERATOR = 0b1111100100101

DARK = 0
LIGHT = 255

# PNG text field that remembers what a saved code says, so it can be redrawn at any size
MESSAGE_KEYWORD = b"Message"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def quiet_zone(version):
    """Width of the white border around the code, in modules."""
    return 4 + version // 4


def _bch_encode(data, generator):
    """Append BCH check bits to `data` (the remainder of a division over GF(2))."""
    check_bits = generator.bit_length() - 1
    remainder = data << check_bits
    while remainder.bit_length() > check_bits:
        remainder ^= generator << (remainder.bit_length() - generator.bit_length())
    return (data << check_bits) | remainder


class _Grid:
    """Square grid of modules that remembers which ones belong to function patterns."""

    def __init__(self, size):
        self.size = size
        self.dark = [[False] * size for _ in range(size)]
        self.function = [[False] * size for _ in range(size)]

    def set_function(self, row, col, dark):
        self.dark[row][col] = dark
        self.function[row][col] = True


# ------------------------------------------------------------ function patterns

def _place_finders(grid):
    """The three 7x7 finder patterns, each with its light separator."""
    size = grid.size
    for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):
        for d_row in range(-1, 8):
            for d_col in range(-1, 8):
                row, col = top + d_row, left + d_col
                if not (0 <= row < size and 0 <= col < size):
                    continue
                inside = 0 <= d_row <= 6 and 0 <= d_col <= 6
                distance = max(abs(d_row - 3), abs(d_col - 3))  # from the center
                grid.set_function(row, col, inside and distance != 2)


def _place_alignment(grid, version):
    """5x5 alignment patterns (version 2+), skipping the ones on the finders."""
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
    """The 15 format bits (ECC level + mask), written twice."""
    bits = _bch_encode(FORMAT_DATA, FORMAT_GENERATOR) ^ FORMAT_XOR_MASK
    size = grid.size

    def bit(i):
        return (bits >> i) & 1 == 1

    # Copy around the top-left finder
    for i in range(6):
        grid.set_function(i, 8, bit(i))
    grid.set_function(7, 8, bit(6))
    grid.set_function(8, 8, bit(7))
    grid.set_function(8, 7, bit(8))
    for i in range(9, 15):
        grid.set_function(8, 14 - i, bit(i))

    # Copy split between the other two finders
    for i in range(8):
        grid.set_function(8, size - 1 - i, bit(i))
    for i in range(8, 15):
        grid.set_function(size - 15 + i, 8, bit(i))


def _place_version_info(grid, version):
    """The 18 version bits (version 7+), written twice."""
    if version < 7:
        return
    bits = _bch_encode(version, VERSION_GENERATOR)
    for i in range(18):
        dark = (bits >> i) & 1 == 1
        near = grid.size - 11 + i % 3
        far = i // 3
        grid.set_function(far, near, dark)   # block left of the top-right finder
        grid.set_function(near, far, dark)   # block above the bottom-left finder


# --------------------------------------------------------------------- data

def _data_positions(grid):
    """Yield (row, col) of every data module in placement order (zig-zag from the bottom right)."""
    size = grid.size
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:  # the vertical timing strip is skipped entirely
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for row in rows:
            for current in (col, col - 1):
                if not grid.function[row][current]:
                    yield row, current
        upward = not upward
        col -= 2


def build_matrix(version, bits):
    """
    Lay out the QR code as a square matrix of booleans (True = dark), without quiet zone.

    Raises ValueError if `bits` doesn't match the data capacity of `version`.
    """
    if not 1 <= version <= 40:
        raise ValueError(f"Invalid QR version: {version}")

    grid = _Grid(17 + 4 * version)
    _place_finders(grid)
    _place_alignment(grid, version)
    _place_timing(grid)
    grid.set_function(grid.size - 8, 8, True)  # the always-dark module
    _place_format_info(grid)
    _place_version_info(grid, version)

    positions = list(_data_positions(grid))
    if len(positions) != len(bits):
        raise ValueError(
            f"Version {version} holds {len(positions)} bits, but {len(bits)} were given"
        )

    for (row, col), bit in zip(positions, bits):
        masked = col % 3 == 0  # mask pattern 2 flips every third column
        grid.dark[row][col] = (bit == "1") != masked

    return grid.dark


# ---------------------------------------------------------------- rendering

def _png_chunk(kind, body):
    checksum = zlib.crc32(kind + body) & 0xFFFFFFFF
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", checksum)


def _encode_png(width, height, rows, message=None):
    """Write an 8-bit grayscale PNG from a list of `width`-byte rows."""
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    raw = b"".join(b"\x00" + row for row in rows)  # filter type 0 on every row
    text = b""
    if message is not None:
        text = _png_chunk(b"tEXt", MESSAGE_KEYWORD + b"\x00" + message.encode("latin-1"))
    return (
        PNG_SIGNATURE
        + _png_chunk(b"IHDR", header)
        + text
        + _png_chunk(b"IDAT", zlib.compress(raw, 9))
        + _png_chunk(b"IEND", b"")
    )


def read_message(png_bytes):
    """Return the message stored by render_png(..., message=...), or None if there isn't one."""
    if not png_bytes.startswith(PNG_SIGNATURE):
        return None
    position = len(PNG_SIGNATURE)
    while position + 8 <= len(png_bytes):
        length, kind = struct.unpack(">I4s", png_bytes[position:position + 8])
        if kind == b"tEXt":
            body = png_bytes[position + 8:position + 8 + length]
            keyword, _, text = body.partition(b"\x00")
            if keyword == MESSAGE_KEYWORD:
                return text.decode("latin-1")
        position += 12 + length  # length field + kind + body + checksum
    return None


def render_png(version, bits, fit, min_scale=1, message=None):
    """
    Draw the QR code (with quiet zone) as PNG bytes.

    Every module is a whole number of pixels wide, so edges stay sharp. The scale
    is the largest one that keeps the square image inside `fit` x `fit` pixels,
    but never below `min_scale`.

    If `message` is given (latin-1 text), it is stored in the PNG so that
    read_message() can recover it later.
    """
    matrix = build_matrix(version, bits)
    quiet = quiet_zone(version)
    full = len(matrix) + 2 * quiet  # modules per side, including quiet zone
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

    return _encode_png(side, side, rows, message)