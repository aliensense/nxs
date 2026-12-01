"""Bytecode disassembler for NXS VM programs: prints a readable listing."""

import struct
from nxs.opcodes import Op, INSTRUCTION_SIZE, instruction_length


def disassemble(bytecode: bytes, *, print_fn=print) -> list[str]:
    """Disassemble bytecode into readable lines. Returns the list and prints
    each line via `print_fn`."""
    lines = []
    pc = 0
    while pc < len(bytecode):
        addr = pc
        opcode = bytecode[pc]
        size = INSTRUCTION_SIZE.get(opcode, 0)

        if size == 0:
            line = f"  {addr:04X}  ??? (0x{opcode:02X})"
            lines.append(line)
            print_fn(line)
            pc += 1
            continue

        # A variable-length instruction carries `len` inline bytes after its
        # header.
        size = instruction_length(bytecode, pc)

        instr = bytecode[pc:pc + size]
        text = _format_instruction(addr, opcode, instr)
        lines.append(text)
        print_fn(text)
        pc += size

    return lines


def _fmt_jmp(addr, instr):
    offset = struct.unpack_from("<h", instr, 1)[0]
    return f"-> 0x{addr + offset:04X} (offset {offset:+d})"

def _fmt_jcond(addr, instr):
    reg = instr[1]
    offset = struct.unpack_from("<h", instr, 2)[0]
    cond = "!= 0" if Op(instr[0]) == Op.JNZ else "== 0"
    return f"r{reg} {cond} -> 0x{addr + offset:04X}"

#: The operator of each ALU opcode that takes a 32-bit immediate.
_ALU_IMM = {Op.AND: "&", Op.OR: "|", Op.ADD: "+", Op.SUB: "-", Op.XOR: "^"}
#: The operator of each ALU opcode over two registers.
_ALU_REG = {Op.ADD_REG: "+", Op.SUB_REG: "-", Op.XOR_REG: "^", Op.MUL_REG: "*", Op.DIVU_REG: "/"}

def _fmt_alu(addr, instr):
    reg, imm, dst = instr[1], struct.unpack_from("<L", instr, 2)[0], instr[6]
    op = Op(instr[0])
    if op == Op.CMP_EQ:
        return f"r{dst} = (r{reg} == 0x{imm:X})"
    if op == Op.CMP_LT:
        # The compare is signed, so the immediate prints as an int32.
        return f"r{dst} = (r{reg} < {struct.unpack_from('<l', instr, 2)[0]})"
    return f"r{dst} = r{reg} {_ALU_IMM[op]} 0x{imm:X}"

def _fmt_alu_reg(addr, instr):
    return f"r{instr[3]} = r{instr[1]} {_ALU_REG[Op(instr[0])]} r{instr[2]}"

def _fmt_shift(addr, instr):
    return f"r{instr[3]} = r{instr[1]} {'<<' if Op(instr[0]) == Op.SHL else '>>'} {instr[2]}"

def _fmt_load(addr, instr):
    dst, off, spec = instr[1], instr[2], instr[3]
    width = spec & 0x07
    if not 1 <= width <= 4:
        return f"r{dst} = buf[{off}] spec=0x{spec:02X}"
    kind = ("i" if spec & 0x10 else "u") + str(8 * width)
    order = "" if width == 1 else ("le" if spec & 0x08 else "be")
    return f"r{dst} = {kind}{order} buf[{off}..+{width}]"

def _fmt_poll(addr, instr):
    reg = struct.unpack_from("<H", instr, 1)[0]
    mask, val, timeout_ms, poll_ms = struct.unpack_from("<LLHH", instr, 3)
    flags = instr[15]
    return (f"[0x{reg:02X}] & 0x{mask:X} {'!=' if flags & 0x01 else '=='} 0x{val:X}, "
            f"every {poll_ms} ms, timeout {timeout_ms} ms" + (", soft" if flags & 0x02 else ""))

def _fmt_select(addr, instr):
    reg, length = instr[1], instr[2]
    targets = [addr + struct.unpack_from("<h", instr, 3 + 2 * i)[0] for i in range(length // 2)]
    return f"r{reg} -> [" + ", ".join(f"0x{t:04X}" for t in targets) + "]"

def _fmt_crc8(addr, instr):
    src_off, length, poly, init, xor_out, dst, style = instr[1:8]
    style_name = "input-lsb" if style else "standard"
    return (f"r{dst} = crc8(buf[{src_off}..+{length}], "
            f"poly=0x{poly:02X}, init=0x{init:02X}, xor_out=0x{xor_out:02X}, "
            f"style={style_name})")

_FORMATTERS = {
    Op.HALT: lambda a, i: "",
    Op.YIELD: lambda a, i: "",
    Op.STORE_SAMPLE: lambda a, i: "",
    Op.ERROR: lambda a, i: f"code={i[1]}",
    Op.LOAD_IMM: lambda a, i: f"r{i[1]} = 0x{struct.unpack_from('<L', i, 2)[0]:08X}",
    Op.MOV: lambda a, i: f"r{i[1]} = r{i[2]}",
    Op.LOAD_U16_BE: lambda a, i: f"r{i[1]} = u16be buf[{i[2]}..+2]",
    Op.LOAD_U8: lambda a, i: f"r{i[1]} = buf[{i[2]}]",
    Op.LOAD_U8_REG: lambda a, i: f"r{i[1]} = buf[r{i[2]}]",
    Op.LOAD: _fmt_load,
    Op.PARAM_LOAD: lambda a, i: f"r{i[1]} = param[{i[2]}]",
    Op.PARAM_STORE: lambda a, i: f"param[{i[1]}] = r{i[2]}",
    Op.CMP_EQ: _fmt_alu,
    Op.AND: _fmt_alu,
    Op.OR: _fmt_alu,
    Op.ADD: _fmt_alu,
    Op.SUB: _fmt_alu,
    Op.XOR: _fmt_alu,
    Op.CMP_LT: _fmt_alu,
    Op.SHL: _fmt_shift,
    Op.SHR: _fmt_shift,
    Op.ADD_REG: _fmt_alu_reg,
    Op.SUB_REG: _fmt_alu_reg,
    Op.XOR_REG: _fmt_alu_reg,
    Op.MUL_REG: _fmt_alu_reg,
    Op.DIVU_REG: _fmt_alu_reg,
    Op.JMP: _fmt_jmp,
    Op.JNZ: _fmt_jcond,
    Op.JZ: _fmt_jcond,
    Op.REG_WRITE: lambda a, i: f"[0x{i[1] | (i[2] << 8):02X}] = 0x{i[3]:02X}",
    Op.REG_READ: lambda a, i: f"r{i[3]} = [0x{i[1] | (i[2] << 8):02X}]",
    Op.REG_READ_BURST: lambda a, i: f"buf[{i[4]}..+{i[3]}] = [0x{i[1] | (i[2] << 8):02X}]",
    Op.REG_XFER: lambda a, i: f"xfer tx=buf[{i[1]}] rx=buf[{i[2]}] len={i[3]}",
    Op.CRC8: _fmt_crc8,
    Op.BUS_WRITE_RAW: lambda a, i: f"bus.write(buf[{i[1]}..+{i[2]}])",
    Op.BUS_READ_RAW: lambda a, i: f"buf[{i[1]}..+{i[2]}] = bus.read()",
    Op.ADC_READ: lambda a, i: f"buf[{i[2]}..+2] = adc(ch={i[1]})",
    Op.I2C_TARGET: lambda a, i: (
        "i2c_target home" if i[1] == 0 else f"i2c_target 0x{i[1]:02X}"),
    Op.MEMCPY_IMM: lambda a, i: (
        f"buf[{i[1]}..+{i[2]}] = "
        + " ".join(f"{b:02X}" for b in i[3:3 + i[2]])
    ),
    Op.MEMCPY: lambda a, i: f"buf[{i[1]}..+{i[3]}] = buf[{i[2]}..+{i[3]}]",
    Op.UART_WRITE: lambda a, i: f"tx 0x{i[1]:02X}",
    Op.UART_CONFIGURE: lambda a, i: f"baud={struct.unpack_from('<L', i, 1)[0]}",
    Op.UART_READ: lambda a, i: f"buf[{i[2]}..+{i[1]}] = uart_rx",
    Op.UART_AVAIL: lambda a, i: f"r{i[1]} = uart_avail",
    Op.UART_READ_REG: lambda a, i: f"buf[r{i[2]}..+{i[1]}] = uart_rx",
    Op.UART_WRITE_RAW: lambda a, i: f"tx buf[{i[1]}..+{i[2]}]",
    Op.EVENT_DIV: lambda a, i: f"div={struct.unpack_from('<H', i, 1)[0]}",
    Op.SLEEP_MS: lambda a, i: f"{struct.unpack_from('<H', i, 1)[0]} ms",
    Op.SLEEP_US: lambda a, i: f"{struct.unpack_from('<H', i, 1)[0]} us",
    Op.ACQ_FRAME: lambda a, i: "acq = rx_backlog_start",
    Op.ACQ_BIAS: lambda a, i: f"acq_bias = {struct.unpack_from('<L', i, 1)[0]} us",
    Op.POLL_REG: _fmt_poll,
    Op.SET_SAMPLE_SIZE: lambda a, i: f"size={i[1]}",
    Op.STORE_SAMPLE_N: lambda a, i: f"size=r{i[1]}",
    Op.STORE_U8: lambda a, i: f"buf[{i[1]}] = r{i[2]}",
    Op.STORE_U8_REG: lambda a, i: f"buf[r{i[1]}] = r{i[2]}",
    Op.REG_WRITE_BURST: lambda a, i: f"[0x{i[1] | (i[2] << 8):02X}] = buf[{i[3]}..+{i[4]}]",
    Op.REG_WRITE_BURST_IMM: lambda a, i: (
        f"[0x{i[1] | (i[2] << 8):02X}..+{i[3]}] = "
        + " ".join(f"{b:02X}" for b in i[4:4 + i[3]])
    ),
    Op.SELECT: _fmt_select,
    Op.CVT64: lambda a, i: f"work[{i[2]}] = (i64) r{i[1]}",
    Op.MUL64: lambda a, i: f"work[{i[3]}] = work[{i[1]}] * work[{i[2]}]",
    Op.ADD64: lambda a, i: f"work[{i[3]}] = work[{i[1]}] + work[{i[2]}]",
    Op.SUB64: lambda a, i: f"work[{i[3]}] = work[{i[1]}] - work[{i[2]}]",
    Op.SHR64: lambda a, i: f"work[{i[3]}] = work[{i[1]}] >> {i[2]}",
    Op.SHL64: lambda a, i: f"work[{i[3]}] = work[{i[1]}] << {i[2]}",
    Op.TRUNC64: lambda a, i: f"r{i[2]} = (i32) work[{i[1]}]",
}


def _format_instruction(addr: int, opcode: int, instr: bytes) -> str:
    """Format a single instruction as a readable string."""
    hex_bytes = " ".join(f"{b:02X}" for b in instr)
    op = Op(opcode)
    name = op.name

    detail = _FORMATTERS.get(op, lambda _a, _i: "")(addr, instr)

    return f"  {addr:04X}  {hex_bytes:<20s} {name:<18s} {detail}"
