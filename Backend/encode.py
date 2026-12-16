# """
# THIS FILE CONTAINS THE FUNCTIONALITY
# OF QR CODE ENCODING

# INPUT: MESSAGE STRING
# OUTPUT: QRCODE BITS
# """

import values
alpha_to_int = values.alpha_to_int  # a^e -> integer
int_to_alpha = values.int_to_alpha  # integer -> e

def get_generator(num_ecc_codewords):
    """
    Build the Reed-Solomon generator polynomial for a QR code:

        g(x) = (x - a^0)(x - a^1)...(x - a^(n-1))

    Returns the coefficients as alpha exponents, highest degree first.
    """
    if num_ecc_codewords >= 255:
        raise ValueError("Number of ECC codewords must be less than 255")

    alpha_to_int = values.alpha_to_int  # a^e -> integer
    int_to_alpha = values.int_to_alpha  # integer -> e

    # Coefficients as alpha exponents, lowest degree first. Starts as the polynomial "1" (a^0).
    poly = [0]

    for root_exp in range(num_ecc_codewords):
        # Multiply poly by (x + a^root_exp), working in integer form.
        times_x = [-1] + [e for e in poly]
        times_const = [(e + root_exp) % 255 for e in poly] + [-1]

        # Addition in GF(256) is XOR.
        product = [alpha_to_int[x] ^ alpha_to_int[c] for x, c in zip(times_x, times_const)]

        # Back to alpha exponents for the next round.
        poly = [int_to_alpha[value] for value in product]

    return list(reversed(poly))

def divide(dividend, divisor):
    """
    Polynomial long division over GF(256), used to compute QR code ECC bytes.

    dividend: list of ints (data codewords)
    divisor:  list of alpha exponents (generator polynomial, highest degree first,
              with -1 meaning a zero coefficient)

    Returns the remainder (the ECC codewords) as a list of 8-bit binary strings.
    """
    alpha_to_int = values.alpha_to_int  # a^e -> integer
    int_to_alpha = values.int_to_alpha  # integer -> e (0 maps to -1)

    num_data = len(dividend)
    num_ecc = len(divisor) - 1

    # Work on a copy, padded with room for the remainder.
    remainder = list(dividend) + [0] * num_ecc

    for i in range(num_data):
        if remainder[i] == 0:
            continue

        lead_exp = int_to_alpha[remainder[i]]

        # Subtract (XOR) the divisor scaled by the leading term.
        for offset, coeff_exp in enumerate(divisor):
            if coeff_exp == -1:  # zero coefficient, nothing to XOR
                continue
            remainder[i + offset] ^= alpha_to_int[(coeff_exp + lead_exp) % 255]

    # The last num_ecc entries are the ECC codewords.
    ecc = remainder[num_data:]
    return [format(byte, "08b") for byte in ecc]

def encode(message):
    """
    Encode a string as a QR data bitstream (byte mode, ECC level H).

    Returns the full data bitstream as a string of '0'/'1' characters,
    padded to the exact number of data codewords for the smallest version
    that fits the message.
    """
    MODE_BYTE = "0100"
    PAD_BYTES = ("11101100", "00010001")  # 0xEC, 0x11, alternating
    capacity = values.version_capacity    # max characters per version (index 0 unused)
    codewords = values.version_codewords  # data codewords per version (index 0 unused)

    length = len(message)

    # Smallest version whose capacity fits the message.
    version = next(
        (v for v in range(1, len(capacity)) if length <= capacity[v]),
        None,
    )
    if version is None:
        raise ValueError("Message too long for any QR version at ECC level H")

    # Character count indicator: 8 bits for versions 1-9, 16 bits for 10-40.
    count_bits = 8 if version < 10 else 16
    count_field = format(length, f"0{count_bits}b")

    message_bits = "".join(format(byte, "08b") for byte in message.encode("utf-8"))
    data = MODE_BYTE + count_field + message_bits

    capacity_bits = codewords[version] * 8

    # Terminator: up to 4 zero bits, fewer if there isn't room.
    data += "0" * min(4, capacity_bits - len(data))

    # Pad with zeros to a byte boundary.
    data += "0" * (-len(data) % 8)

    # Fill the remaining space with alternating pad bytes.
    num_pad_bytes = (capacity_bits - len(data)) // 8
    for i in range(num_pad_bytes):
        data += PAD_BYTES[i % 2]

    return data

def _interleave(blocks):
    """
    Take one item from each block in turn:
    
    block0[0], block1[0], ..., block0[1], ...
    """
    longest = max(len(block) for block in blocks)
    return [block[i] for i in range(longest) for block in blocks if i < len(block)]

def generate_qr_bits(message):
    """
    Turn a message into the final QR bitstream (ECC level H): data and ECC
    codewords split into blocks, interleaved, plus remainder bits.

    Returns the bits as a string of '0'/'1' characters.
    """
    if not message:
        raise ValueError("Message is empty")

    # (1) Encode the message into data codewords; raises ValueError if too long.
    data_bits = encode(message)
    codewords = [int(data_bits[i:i + 8], 2) for i in range(0, len(data_bits), 8)]
    version = values.version_codewords.index(len(codewords))

    # (2) Split the data codewords into blocks (group 1 first, then group 2).
    structure = values.ec_structure
    num_ecc = structure["divisor_length"][version]
    block_sizes = (
        [structure["g1_codewords"][version]] * structure["g1_blocks"][version]
        + [structure["g2_codewords"][version]] * structure["g2_blocks"][version]
    )

    data_blocks = []
    position = 0
    for size in block_sizes:
        data_blocks.append(codewords[position:position + size])
        position += size

    # (3) Compute the ECC codewords (8-bit strings) for each block.
    generator = get_generator(num_ecc)
    ecc_blocks = [divide(block, generator) for block in data_blocks]

    # (4) Interleave data, then ECC, then add the remainder bits.
    data_part = "".join(format(cw, "08b") for cw in _interleave(data_blocks))
    ecc_part = "".join(_interleave(ecc_blocks))
    remainder_bits = "0" * values.remainder[version]

    return data_part + ecc_part + remainder_bits

