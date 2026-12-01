"""The rewrite pass of a compiled program before its layout: jumps threaded and dropped, dispatches and compares folded into branches, dead and repeated work removed, masks and zero loads shortened."""

from __future__ import annotations

import bisect
import struct
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from nxs.opcodes import Op
from nxs.personality.dsl.errors import CompileError
from nxs.personality.dsl.fields import MAX_PARAMS, VM_SAMPLE_BUF_SIZE

#: Opcodes that return VM_YIELD, letting the runner observe a STOP request.
YIELDING = frozenset({Op.YIELD, Op.SLEEP_MS, Op.SLEEP_US})

#: Opcodes after which no instruction runs in line.
_TERMINAL = frozenset({Op.JMP, Op.HALT, Op.ERROR, Op.SELECT})
#: Opcodes that write their register and nothing else, and never fault.
_PURE = frozenset({Op.LOAD_IMM, Op.MOV, Op.CMP_EQ, Op.AND, Op.OR, Op.CMP_LT, Op.ADD, Op.SUB,
                   Op.XOR, Op.SHL, Op.SHR, Op.ADD_REG, Op.SUB_REG, Op.XOR_REG, Op.MUL_REG})

#: The operand bytes that name registers: the ones an opcode reads, then the
#: one it writes. `XOR_REG r, r, d` reads nothing (`_operands`).
_REGISTERS: Dict[int, Tuple[Tuple[int, ...], Tuple[int, ...]]] = {
    Op.LOAD_IMM: ((), (1,)), Op.MOV: ((2,), (1,)), Op.LOAD_U16_BE: ((), (1,)),
    Op.LOAD_U8: ((), (1,)), Op.LOAD_U8_REG: ((2,), (1,)), Op.LOAD: ((), (1,)),
    Op.PARAM_LOAD: ((), (1,)), Op.PARAM_STORE: ((2,), ()),
    Op.CMP_EQ: ((1,), (6,)), Op.AND: ((1,), (6,)), Op.OR: ((1,), (6,)), Op.CMP_LT: ((1,), (6,)),
    Op.ADD: ((1,), (6,)), Op.SUB: ((1,), (6,)), Op.XOR: ((1,), (6,)), Op.CRC8: ((), (6,)),
    Op.SHL: ((1,), (3,)), Op.SHR: ((1,), (3,)),
    Op.ADD_REG: ((1, 2), (3,)), Op.SUB_REG: ((1, 2), (3,)), Op.XOR_REG: ((1, 2), (3,)),
    Op.MUL_REG: ((1, 2), (3,)), Op.DIVU_REG: ((1, 2), (3,)),
    Op.JNZ: ((1,), ()), Op.JZ: ((1,), ()), Op.SELECT: ((1,), ()),
    Op.REG_READ: ((), (3,)), Op.UART_AVAIL: ((), (1,)), Op.UART_READ_REG: ((2,), ()),
    Op.STORE_SAMPLE_N: ((1,), ()), Op.STORE_U8: ((2,), ()), Op.STORE_U8_REG: ((1, 2), ()),
    Op.CVT64: ((1,), ()), Op.TRUNC64: ((), (2,)),
}


@dataclass(frozen=True)
class Keep:
    """What the rewrite keeps of a program: the patch sites, each
    `(offset, size)` a runner writes, the probe's end, where a camera run
    past its probe starts and which no rewrite moves code across, and the
    values a run stages each parameter with, by its index. Every runner
    refuses a value the parameter does not declare, so a dispatch on a
    parameter no instruction stores reaches those values alone. Every
    offset is one the compile took during emission."""
    sites: Tuple[Tuple[int, int], ...] = ()
    probe_end: int = 0
    values: Dict[int, Sequence[int]] = field(default_factory=dict)
    #: The bits a register read can set: a byte unless the I²C profile reads
    #: wider values; 0 where the program reads no register.
    read_mask: int = 0
    #: Back-to-back sleeps merge: a program that runs once, whose runner
    #: slices a wait at its own abort latency.
    merge_sleeps: bool = False


@dataclass(eq=False)
class _Node:
    """One instruction: its opcode, its bytes with the branch slots unset,
    the nodes its slots name (None for the program's end), its offset as
    emitted (-1 for one the rewrite made), whether a patch site lies in it,
    and whether it closes a loop of a fixed count, which takes no yield."""
    op: int
    body: bytes
    targets: List[Optional["_Node"]]
    raw: int
    keep: bool = False
    bounded: bool = False


def plain(instructions: Sequence[Tuple[bytes, Tuple[str, ...]]],
          labels: Dict[str, int]) -> bytes:
    """The program as emitted: each branch slot holds its label's offset
    from the branch's start."""
    out = bytearray()
    for data, targets in instructions:
        body = bytearray(data)
        for i, label in enumerate(targets):
            if label not in labels:
                raise CompileError(f"Undefined label: '{label}'")
            struct.pack_into("<h", body, _slot(data[0], i), labels[label] - len(out))
        out += body
    return bytes(out)


def _pure(node: _Node) -> bool:
    """Whether `node` does nothing but write its register: no bus, no
    buffer, no parameter file, and no fault its operands can raise."""
    if node.op in _PURE:
        return True
    width = {Op.LOAD_U8: 1, Op.LOAD_U16_BE: 2,
             Op.LOAD: node.body[3] & 0x07 if node.op == Op.LOAD else 0}.get(node.op)
    if width is not None:
        return 1 <= width <= 4 and node.body[2] + width <= VM_SAMPLE_BUF_SIZE
    return node.op == Op.PARAM_LOAD and node.body[2] < MAX_PARAMS


def _operands(node: _Node) -> Tuple[set, set]:
    """The registers `node` reads and the ones it writes."""
    read, written = _REGISTERS.get(node.op, ((), ()))
    if node.op == Op.XOR_REG and node.body[1] == node.body[2]:
        read = ()
    return {node.body[k] for k in read}, {node.body[k] for k in written}


def _slot(op: int, i: int) -> int:
    """The byte of a branch's `i`-th 16-bit offset."""
    if op == Op.JMP:
        return 1
    if op in (Op.JZ, Op.JNZ):
        return 2
    return 3 + 2 * i


class Rewrite:
    """A program `_Emitter.build` rewrites before it lays it out: its
    instructions as nodes in layout order, the entries a run starts at
    besides the first node, and the probe's end as emitted. `run` threads
    jump chains, drops a jump to the next instruction, makes a jump to a
    halt the halt, inverts a branch over a jump, removes unreachable code,
    makes a dispatch on a parameter a jump or a branch, folds a compare
    whose result only a branch reads into it, drops a mask that keeps every
    bit its operand can hold, merges branches to the same code, and drops
    a companion bracket the bus is already in, a store of what was just
    loaded and a value no instruction reads, and makes a run-once
    program's back-to-back sleeps one, to a fixpoint, then zeroes a register
    with `XOR_REG`. It never removes or changes an instruction a patch site
    lies in and keeps every run entry; `layout` places each offset the
    compile took during emission in the built program."""

    def __init__(self, instructions: Sequence[Tuple[bytes, Tuple[str, ...]]],
                 labels: Dict[str, int], keep: Keep, bounded: set):
        self._starts: List[int] = []
        at = 0
        for data, _targets in instructions:
            self._starts.append(at)
            at += len(data)
        self._raw_size = at
        index = {raw: i for i, raw in enumerate(self._starts)}
        self._nodes = [_Node(data[0], data, [], raw)
                       for (data, _t), raw in zip(instructions, self._starts)]

        def node_at(raw: int) -> Optional[_Node]:
            return None if raw == at else self._nodes[index[raw]]

        for node, (_data, targets) in zip(self._nodes, instructions):
            node.targets = [node_at(labels[label]) for label in targets]
            node.bounded = node.raw in bounded
        for offset, size in keep.sites:
            first = bisect.bisect_right(self._starts, offset) - 1
            for raw in self._starts[first:]:
                if raw >= offset + size:
                    break
                self._nodes[index[raw]].keep = True
        self._entries: List[Optional[_Node]] = [node_at(keep.probe_end)]
        self._probe_end = keep.probe_end
        self._values = keep.values
        self._read_mask = keep.read_mask
        self._merge_sleeps = keep.merge_sleeps

    def run(self) -> None:
        """Rewrite to a fixpoint, then give every backward branch the yield
        it had."""
        while (self._jumps() | self._dispatches() | self._compares() | self._masks()
               | self._same_arms() | self._brackets() | self._dead() | self._sleeps()):
            pass
        self._zeros()
        self._keep_yields()

    def layout(self) -> Tuple[bytes, Callable[[int], int]]:
        """The program's bytes, and the placement of an offset as emitted:
        an instruction's start lands on its node, or on the next node where
        the rewrite removed it; an offset inside an instruction lands inside
        its node, which a patch site keeps unchanged."""
        offsets: Dict[int, int] = {}
        at = 0
        for node in self._nodes:
            offsets[id(node)] = at
            at += len(node.body)
        total = at
        out = bytearray()
        for node in self._nodes:
            body = bytearray(node.body)
            for i, t in enumerate(node.targets):
                rel = (total if t is None else offsets[id(t)]) - offsets[id(node)]
                struct.pack_into("<h", body, _slot(node.op, i), rel)
            out += body
        by_raw = {node.raw: offsets[id(node)] for node in self._nodes if node.raw >= 0}
        kept = {node.raw for node in self._nodes if node.keep}
        placed: Dict[int, int] = {}
        following = total
        for raw in reversed(self._starts):
            following = by_raw.get(raw, following)
            placed[raw] = following
        starts, raw_size = self._starts, self._raw_size

        def place(offset: int) -> int:
            if offset == raw_size:
                return total
            if offset in placed:
                return placed[offset]
            start = starts[bisect.bisect_right(starts, offset) - 1]
            if start not in kept:
                raise CompileError(f"internal: offset {offset} lies inside an instruction "
                                   f"the rewrite changed")
            return placed[start] + offset - start

        return bytes(out), place

    # ── what the rewrites ask ──────────────────────────────────

    def _after(self, i: int) -> Optional[_Node]:
        """The node after `nodes[i]` in layout, None past the last."""
        return self._nodes[i + 1] if i + 1 < len(self._nodes) else None

    def _positions(self) -> Dict[int, int]:
        """Each node's index in layout, by `id`."""
        return {id(node): i for i, node in enumerate(self._nodes)}

    def _referenced(self) -> Dict[int, int]:
        """How many branch slots name each node, by `id`."""
        refs: Dict[int, int] = {}
        for node in self._nodes:
            for t in node.targets:
                if t is not None:
                    refs[id(t)] = refs.get(id(t), 0) + 1
        return refs

    def _is_entry(self, node: _Node) -> bool:
        return node is self._nodes[0] or any(e is node for e in self._entries)

    def _probing(self, node: Optional[_Node]) -> bool:
        """Whether `node` lies in the probe, below the probe's end."""
        return node is not None and 0 <= node.raw < self._probe_end

    def _yields_at(self, i: int, target: _Node) -> bool:
        """Whether a backward branch at `nodes[i]` to `target` yields at its
        source or at its target."""
        return target.op in YIELDING or (i > 0 and self._nodes[i - 1].op in YIELDING)

    def _alone(self, node: _Node, refs: Dict[int, int]) -> bool:
        """Whether only the instruction before `node` runs into it: no slot
        names it and no run starts at it."""
        return not node.keep and not refs.get(id(node)) and not self._is_entry(node)

    def _live_out(self) -> List[set]:
        """The registers each node's successors may read before writing."""
        n = len(self._nodes)
        position = self._positions()
        uses, defs, succ = [], [], []
        for i, node in enumerate(self._nodes):
            read, written = _operands(node)
            uses.append(read)
            defs.append(written)
            nxt = [position[id(t)] for t in node.targets if t is not None]
            if node.op not in _TERMINAL and i + 1 < n:
                nxt.append(i + 1)
            succ.append(nxt)
        live_in = [set() for _ in range(n)]
        live_out = [set() for _ in range(n)]
        changed = True
        while changed:
            changed = False
            for i in range(n - 1, -1, -1):
                out = set().union(*(live_in[s] for s in succ[i])) if succ[i] else set()
                inn = uses[i] | (out - defs[i])
                if out != live_out[i] or inn != live_in[i]:
                    live_out[i], live_in[i] = out, inn
                    changed = True
        return live_out

    def _remove(self, i: int, to: Optional[_Node]) -> None:
        """Remove `nodes[i]`, every slot and entry naming it naming `to`
        instead."""
        gone = self._nodes.pop(i)
        for node in self._nodes:
            node.targets = [to if t is gone else t for t in node.targets]
        self._entries = [to if e is gone else e for e in self._entries]

    # ── the jump rewrites ──────────────────────────────────────

    def _jumps(self) -> bool:
        changed = self._thread()
        changed |= self._halts()
        changed |= self._invert()
        changed |= self._drop_next()
        changed |= self._drop_unreachable()
        return changed

    def _thread(self) -> bool:
        """A slot naming an unconditional jump names that jump's target, to
        the end of the chain. A slot that would turn backward keeps its
        target unless the new one yields or the branch follows a yield."""
        changed = False
        position = self._positions()
        for i, node in enumerate(self._nodes):
            if node.keep:
                continue
            for k, t in enumerate(node.targets):
                final, seen = t, set()
                while (final is not None and final.op == Op.JMP and not final.keep
                       and id(final) not in seen):
                    seen.add(id(final))
                    final = final.targets[0]
                if final is t or final is node:
                    continue
                if final is not None and position[id(final)] <= i and not self._yields_at(i, final):
                    continue
                node.targets[k] = final
                changed = True
        return changed

    def _halts(self) -> bool:
        """A jump to a halt in its own region is the halt."""
        changed = False
        for node in self._nodes:
            t = node.targets[0] if node.op == Op.JMP else None
            if (not node.keep and t is not None and t.op == Op.HALT
                    and self._probing(t) == self._probing(node)):
                node.op, node.body, node.targets = Op.HALT, bytes([Op.HALT]), []
                changed = True
        return changed

    def _invert(self) -> bool:
        """`Jcc A; JMP B; A:` is `J!cc B; A:` when nothing else reaches the
        jump."""
        refs = self._referenced()
        for i, node in enumerate(self._nodes):
            jump = self._after(i)
            if (node.op not in (Op.JZ, Op.JNZ) or node.keep or jump is None
                    or jump.op != Op.JMP or jump.keep or refs.get(id(jump))
                    or self._is_entry(jump) or node.targets[0] is not self._after(i + 1)):
                continue
            target = jump.targets[0]
            if (target is not None and self._positions()[id(target)] <= i
                    and not self._yields_at(i, target)):
                continue
            node.op = Op.JZ if node.op == Op.JNZ else Op.JNZ
            node.body = bytes([node.op]) + node.body[1:]
            node.targets = [target]
            self._remove(i + 1, self._after(i + 1))
            return True
        return False

    def _drop_next(self) -> bool:
        """A jump to the instruction after it is no instruction."""
        changed = False
        i = 0
        while i < len(self._nodes):
            node = self._nodes[i]
            if node.op == Op.JMP and not node.keep and node.targets[0] is self._after(i):
                self._remove(i, self._after(i))
                changed = True
                continue
            i += 1
        return changed

    def _drop_unreachable(self) -> bool:
        """Remove what no run reaches from an entry or a patch site."""
        roots = self._nodes[:1] + [e for e in self._entries if e is not None]
        roots += [node for node in self._nodes if node.keep]
        position = self._positions()
        reached = set()
        todo = [position[id(r)] for r in roots]
        while todo:
            i = todo.pop()
            if i in reached:
                continue
            reached.add(i)
            node = self._nodes[i]
            todo += [position[id(t)] for t in node.targets if t is not None]
            if node.op not in _TERMINAL and i + 1 < len(self._nodes):
                todo.append(i + 1)
        if len(reached) == len(self._nodes):
            return False
        self._nodes = [node for i, node in enumerate(self._nodes) if i in reached]
        return True

    # ── the dispatch and compare rewrites ──────────────────────

    def _dispatches(self) -> bool:
        """A `SELECT` on a parameter no instruction stores, whose staged
        values all take one block, is a jump to it, and a two-way one on a
        parameter that takes 0 and 1 is `JNZ` to the 1 block then a jump to
        the 0 block: a run stages a declared value alone, so the table's
        fault on any other never fires. The `SELECT` stays where a program
        stores the parameter, since a run leaves what it stores for the next."""
        stored = {node.body[1] for node in self._nodes if node.op == Op.PARAM_STORE}
        refs = self._referenced()
        for i, node in enumerate(self._nodes):
            load = self._nodes[i - 1] if i else None
            if (node.op != Op.SELECT or not self._alone(node, refs) or load is None
                    or load.op != Op.PARAM_LOAD or load.body[1] != node.body[1]
                    or load.body[2] in stored):
                continue
            values = self._values.get(load.body[2], ())
            if not values or len(values) > len(node.targets) or max(values) >= len(node.targets):
                continue
            if len({id(node.targets[v]) for v in values}) == 1:
                self._nodes[i] = _Node(Op.JMP, struct.pack("<Bh", Op.JMP, 0),
                                       [node.targets[values[0]]], node.raw)
                return True
            if len(values) != 2 or 0 not in values or 1 not in values:
                continue
            reg = node.body[1]
            self._nodes[i] = _Node(Op.JNZ, struct.pack("<BBh", Op.JNZ, reg, 0),
                                   [node.targets[1]], node.raw)
            self._nodes.insert(i + 1, _Node(Op.JMP, struct.pack("<Bh", Op.JMP, 0),
                                            [node.targets[0]], -1))
            return True
        return False

    def _compares(self) -> bool:
        """A compare whose result only the branch after it reads folds into
        the branch: `CMP_EQ x, 0` then `JZ` is `JNZ x`, and a one-bit mask
        `AND x, b` then `CMP_EQ b` then a branch is the branch on the mask."""
        refs = self._referenced()
        live_out = None
        for i, node in enumerate(self._nodes[:-1]):
            branch = self._nodes[i + 1]
            if (node.op != Op.CMP_EQ or branch.op not in (Op.JZ, Op.JNZ)
                    or node.keep or not self._alone(branch, refs)
                    or branch.body[1] != node.body[6]):
                continue
            src = node.body[1]
            imm = struct.unpack_from("<I", node.body, 2)[0]
            mask = self._nodes[i - 1] if i else None
            if imm == 0:
                op = Op.JZ if branch.op == Op.JNZ else Op.JNZ
            elif (imm & (imm - 1) == 0 and mask is not None and mask.op == Op.AND
                  and mask.body[6] == src and struct.unpack_from("<I", mask.body, 2)[0] == imm
                  and self._alone(node, refs)):
                op = branch.op
            else:
                continue
            if live_out is None:
                live_out = self._live_out()
            if node.body[6] in live_out[i + 1]:
                continue
            branch.op = op
            branch.body = struct.pack("<BB", op, src) + branch.body[2:]
            self._remove(i, branch)
            return True
        return False

    # ── the arm, bracket, dead value and sleep rewrites ────────

    def _same_arms(self) -> bool:
        """A branch whose taken and untaken way run the same code is no
        instruction, and a `SELECT` slot naming code another slot's runs
        alike names that slot's."""
        position = self._positions()
        for i, node in enumerate(self._nodes):
            if node.keep:
                continue
            if node.op in (Op.JZ, Op.JNZ) and self._alike(node.targets[0], self._after(i), position):
                self._remove(i, self._after(i))
                return True
            if node.op != Op.SELECT:
                continue
            for k, t in enumerate(node.targets):
                same = next((u for u in node.targets[:k] if u is not t
                             and self._alike(u, t, position)), None)
                if same is not None:
                    node.targets[k] = same
                    return True
        return False

    def _alike(self, a: Optional[_Node], b: Optional[_Node], position: Dict[int, int]) -> bool:
        """Whether the code from `a` and the code from `b` run alike: the same
        instructions in the same region, each jump followed as the run
        follows it, up to a node both reach or a halt or a fault of the same
        bytes. No patch site lies on either way."""
        for _ in range(64):
            a, b = self._through(a), self._through(b)
            if a is b:
                return True
            if (a is None or b is None or a.keep or b.keep or a.op != b.op or a.body != b.body
                    or a.targets != b.targets or self._probing(a) != self._probing(b)):
                return False
            if a.op in _TERMINAL:
                return a.op in (Op.HALT, Op.ERROR)
            a, b = self._after(position[id(a)]), self._after(position[id(b)])
        return False

    @staticmethod
    def _through(node: Optional[_Node]) -> Optional[_Node]:
        """`node`, or the end of the jump chain that starts at it."""
        seen = set()
        while node is not None and node.op == Op.JMP and not node.keep and id(node) not in seen:
            seen.add(id(node))
            node = node.targets[0]
        return node

    def _brackets(self) -> bool:
        """`I2C_TARGET 0` then `I2C_TARGET x` with the bus at `x` on every way
        in is no instruction: the bracket closes and opens on one device."""
        at = self._targets_in()
        refs = self._referenced()
        for i, node in enumerate(self._nodes[:-1]):
            reopen = self._nodes[i + 1]
            if (node.op == Op.I2C_TARGET and node.body[1] == 0 and not node.keep
                    and reopen.op == Op.I2C_TARGET and reopen.body[1] != 0
                    and self._alone(reopen, refs) and at[i] == reopen.body[1]):
                self._remove(i + 1, self._after(i + 1))
                self._remove(i, self._after(i))
                return True
        return False

    def _targets_in(self) -> List[Optional[int]]:
        """The I2C target each node runs with where every way in agrees,
        None where they differ or a run starts there: an `I2C_TARGET` sets
        it."""
        n = len(self._nodes)
        position = self._positions()
        preds: List[List[int]] = [[] for _ in range(n)]
        for i, node in enumerate(self._nodes):
            for t in node.targets:
                if t is not None:
                    preds[position[id(t)]].append(i)
            if node.op not in _TERMINAL and i + 1 < n:
                preds[i + 1].append(i)
        unset = -1
        at = [unset] * n
        changed = True
        while changed:
            changed = False
            for i, node in enumerate(self._nodes):
                ins = [self._nodes[p].body[1] if self._nodes[p].op == Op.I2C_TARGET else at[p]
                       for p in preds[i]]
                ins = [v for v in ins if v != unset] + ([None] if self._is_entry(node) else [])
                value = ins[0] if ins and all(v == ins[0] for v in ins) else (None if ins else unset)
                if value != at[i]:
                    at[i] = value
                    changed = True
        return [None if v == unset else v for v in at]

    def _dead(self) -> bool:
        """An instruction whose one effect is a register no instruction after
        it reads is no instruction, and so is a `PARAM_STORE` of the value
        the `PARAM_LOAD` before it loaded from the same parameter."""
        live_out = self._live_out()
        refs = self._referenced()
        for i, node in enumerate(self._nodes):
            load = self._nodes[i - 1] if i else None
            if (node.op == Op.PARAM_STORE and load is not None and load.op == Op.PARAM_LOAD
                    and load.body[1] == node.body[2] and load.body[2] == node.body[1]
                    and self._alone(node, refs)):
                self._remove(i, self._after(i))
                return True
            written = _operands(node)[1]
            if not node.keep and _pure(node) and written and not written & live_out[i]:
                self._remove(i, self._after(i))
                return True
        return False

    def _sleeps(self) -> bool:
        """Back-to-back `SLEEP_MS` of a run-once program are one sleep of
        their sum."""
        if not self._merge_sleeps:
            return False
        refs = self._referenced()
        for i, node in enumerate(self._nodes[:-1]):
            second = self._nodes[i + 1]
            if node.op == Op.SLEEP_MS == second.op and not node.keep and self._alone(second, refs):
                total = sum(struct.unpack_from("<H", n.body, 1)[0] for n in (node, second))
                if total <= 0xFFFF:
                    node.body = struct.pack("<BH", Op.SLEEP_MS, total)
                    self._remove(i + 1, self._after(i + 1))
                    return True
        return False

    # ── the mask and zero rewrites ─────────────────────────────

    def _masks(self) -> bool:
        """An `AND r, m, r` that keeps every bit `r` can hold is no
        instruction: after a register read of the bits `read_mask` names,
        after a right shift of a 32-bit value, and before a `STORE_U8` that
        keeps the low byte alone of a register no instruction after reads."""
        refs = self._referenced()
        live_out = None
        for i, node in enumerate(self._nodes):
            if node.op != Op.AND or node.body[1] != node.body[6] or not self._alone(node, refs):
                continue
            reg, mask = node.body[1], struct.unpack_from("<I", node.body, 2)[0]
            before = self._nodes[i - 1] if i else None
            held = 0
            if before is not None and before.op == Op.REG_READ and before.body[3] == reg:
                held = self._read_mask
            elif before is not None and before.op == Op.SHR and before.body[3] == reg:
                held = 0xFFFFFFFF >> (before.body[2] & 31)
            if held and held & ~mask == 0:
                self._remove(i, self._after(i))
                return True
            store = self._after(i)
            if (store is None or store.op != Op.STORE_U8 or store.body[2] != reg
                    or mask & 0xFF != 0xFF):
                continue
            if live_out is None:
                live_out = self._live_out()
            if reg not in live_out[i + 1]:
                self._remove(i, store)
                return True
        return False

    def _zeros(self) -> None:
        """`LOAD_IMM r, 0` is `XOR_REG r, r, r`, two bytes shorter."""
        for node in self._nodes:
            if (node.op == Op.LOAD_IMM and not node.keep
                    and struct.unpack_from("<I", node.body, 2)[0] == 0):
                reg = node.body[1]
                node.op, node.body = Op.XOR_REG, bytes([Op.XOR_REG, reg, reg, reg])

    def _keep_yields(self) -> None:
        """A backward jump with no yield at its source or its target, which
        a removal left so, takes the `SLEEP_US 0` the emitter gives one."""
        i = 0
        while i < len(self._nodes):
            node = self._nodes[i]
            back = (node.targets[0] if node.op in (Op.JMP, Op.JZ, Op.JNZ)
                    and node.targets[0] is not None else None)
            if back is not None and not node.bounded and self._positions()[id(back)] <= i \
                    and not self._yields_at(i, back):
                pause = _Node(Op.SLEEP_US, struct.pack("<BH", Op.SLEEP_US, 0), [], node.raw)
                node.raw = -1
                for other in self._nodes:
                    other.targets = [pause if t is node else t for t in other.targets]
                self._entries = [pause if e is node else e for e in self._entries]
                self._nodes.insert(i, pause)
                i += 1
            i += 1
