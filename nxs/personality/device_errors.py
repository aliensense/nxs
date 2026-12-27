"""What a device refuses with: the errno values it returns, the reason behind each code, the exception a refusal
raises, and the firmware step's refusals with the words every path prints them in (`firmware_refusal`)."""

import errno
import os
import re
import shlex
import sys
from dataclasses import dataclass
from typing import Mapping, Optional, Sequence

from nxs._generated_constants import NxsDevices, OpErrors


class DeviceRefused(RuntimeError):
    """The device answered and said no, distinct from a dead link. `code` is
    the device's positive errno in its own libc numbering."""

    def __init__(self, code: int, reason: str):
        super().__init__(reason)
        self.code = code

# EBUSY against a command that needs the stage to itself; the store and the
# LOAD verdict share it, XFER_ERR_REASON keeps its own text.
SESSION_LIVE_REASON = ("a transfer session is live (an upload or firmware "
                       "push holds the device) — retry in a few seconds; a "
                       "session whose holder has gone silent is reclaimed "
                       "automatically")

# ENOTSUP from LOAD and the store: the image format gate (Interface Description §10.1). An NXS Hub, graph
# or module image the device log names never reaches a pod, whose store takes personalities alone.
FORMAT_NEWER_REASON = ("the NXS Pod does not take this image: it needs a newer firmware "
                       "(nxs <nxs-pod> run firmware <file>)")

# Device store-op errno to reason (device libc numbering). The I2C path reads
# the errno from CMD_ERROR, the Cyphal path from `aliensense.nxs.cmd_error`.
STORE_ERR_REASON = {
    16: SESSION_LIVE_REASON,                                            # EBUSY
    61: "no personality image loaded; upload a personality first",               # ENODATA
    28: "the personality store has no room for the image",              # ENOSPC
    2:  "the socket is empty, or the device has no such socket",        # ENOENT
    5:  "flash (NVS) write error",                                      # EIO
    134: FORMAT_NEWER_REASON,                                           # ENOTSUP
}

# STORE_PERSIST (identity commit) shares the error channel with the store ops,
# but EINVAL here is a rejected record.
COMMISSION_ERR_REASON = {
    22: "identity record rejected (node-id or subject-id out of range)",  # EINVAL
    5:  "flash (NVS) write error",                                        # EIO
}

# Transfer-session refusals, keyed by the device's errno numbers (Zephyr
# newlib values, which match Linux here; macOS differs).
XFER_ERR_REASON = {
    16: "another session is live (an upload, a firmware push or a calibration "
        "procedure) — retry when it ends, or release it with SESSION_ABORT",  # EBUSY
    71: "a chunk arrived outside its session: no upload or firmware push is "
        "open",                                                       # EPROTO
    27: "image exceeds the device staging buffer",                    # EFBIG
    2:  "no transfer session to release",                             # ENOENT
    11: "the device dropped the command before dispatch (queue full) — "
        "retry",                                                      # EAGAIN
}

# CMD_LOAD's verdict: the device confirms the parse before "Uploaded" means
# anything.
LOAD_ERR_REASON = {
    16: SESSION_LIVE_REASON,                                            # EBUSY
    61: "the staged image arrived short of the announced size — bytes were "
        "lost in transit; re-run the upload",                         # ENODATA
    8:  "the device rejected the image: not a valid personality image (corrupt "
        "content — detail in the device log)",                        # ENOEXEC
    134: FORMAT_NEWER_REASON,                                           # ENOTSUP
    11: "the device dropped the command before dispatch (queue full) — "
        "retry",                                                      # EAGAIN
    5:  "the file pull failed on the device (server silent past the "
        "retry budget, or a refused write) — retry the upload",       # EIO
}

# Calibration errnos in the device's numbering: its libc diverges from glibc
# above 71 (EBADMSG 77, ETIMEDOUT 116, ECANCELED 140).
CALIB_ERR_REASON = {
    22: "calibration record rejected (bad version or non-finite values)",  # EINVAL
    19: "device has no calibration engine",                                              # ENODEV
    5:  "flash (NVS) write error",                                                       # EIO
    16: "another calibration procedure is running",                                      # EBUSY
    11: "insufficient rotation coverage or samples",                                     # EAGAIN
    34: "degenerate fit (cloud is not an ellipsoid)",                                    # ERANGE
    77: "fit failed the sphere self-check (iron near the NXS Pod, or a sweep "
        "that never inverted an axis) — the collection is closed, run again",           # EBADMSG
    116: "timed out waiting for stillness",                                              # ETIMEDOUT
    95: "the loaded personality has no source for this calibration",                 # EOPNOTSUPP
    61: "the loaded personality is not measuring; no samples for this calibration",  # ENODATA
    140: "procedure cancelled (host abort or personality change)",                           # ECANCELED
}

# DFU begin/write/finish errnos.
DFU_ERR_REASON = {
    16: "a firmware update is already in progress",   # EBUSY
    22: "image rejected (bad size, type, or state)",  # EINVAL
    5:  "flash write error",                          # EIO
    8:  "the staged bytes are not an MCUboot image — push "
        "zephyr.signed.bin, not zephyr.bin",          # ENOEXEC
    61: "no image data staged, or the image ends before the length its "
        "header declares",                            # ENODATA
    2:  "the DFU session was evicted (the host went silent mid-push) — "
        "restart the push",                           # ENOENT
}

# Cyphal file-pull start (LOAD_FROM_FILE / BEGIN_SOFTWARE_UPDATE) reasons; both
# commands share the device's single file client.
PULL_ERR_REASON = {
    16: "another file transfer is already in progress",  # EBUSY
    22: "no valid file-server node for the pull",        # EINVAL
    5:  "flash write error",                             # EIO
    8:  "the pulled file is not an MCUboot image — serve "
        "zephyr.signed.bin, not zephyr.bin",             # ENOEXEC
    61: "the pulled file ends before the length its header declares",  # ENODATA
    28: "the image is larger than the update slot",                     # ENOSPC
    116: "no response from the file server",                           # ETIMEDOUT
}

# The verdict of a camera run: the map's `ERROR` when its commit ends FAULT
# (the device's libc numbering: ETIMEDOUT 116, EILSEQ 138, ECANCELED 140).
CAM_VERDICT_REASON = {
    5:   "the sensor stopped answering past the register retries",      # EIO
    6:   "the personality names no I²C address or bus profile",         # ENXIO
    19:  "no sensor answered at the personality's address",             # ENODEV
    116: "a poll did not see its value within its timeout",             # ETIMEDOUT
    62:  "the run reached its bound",                                   # ETIME
    140: "the run was aborted",                                         # ECANCELED
    8:   "the CAMERA socket holds a click personality, not a cam one",  # ENOEXEC
    9:   "the CAMERA socket's cam personality does not parse; reinstall it: "
         "nxs compose",                                                  # EBADF
    14:  "the personality's program faulted; the NXS Pod's log names the "
         "instruction",                                                 # EFAULT
    13:  "the cam personality is sealed under another key than the "
         "NXS Pod's firmware holds; the NXS Pod's log names both keys", # EACCES
    27:  "the personality's program is larger than the NXS Pod's camera "
         "runner holds",                                                # EFBIG
    71:  "the personality's program raised an error of its own; the "
         "NXS Pod's log names the instruction",                            # EPROTO
    134: "the personality's I2C profile tops out below the NXS Pod bus's "
         "clock",                                                       # ENOTSUP
    138: "a register read did not match the value the personality "
         "expects",                                                     # EILSEQ
    133: "the CAMERA socket took another image between the run's accept and its "
         "load; run it again",                                          # ESTALE
}

# A map commit that ended FAULT, the map's `ERROR`: its own refusals, else its run's verdict
# (`src/personality/client/DeviceErrors.h`, COMMIT then CAM_VERDICT).
COMMIT_ERR_REASON = {
    **CAM_VERDICT_REASON,
    22:  "the commit broke a rule: one owner and one kind, rows the door "
         "serves and may write, listed values, a RUN in standby",       # EINVAL
    140: "the commit was aborted",                                      # ECANCELED
}

#: The device's errno numbering, its C library's (newlib's): `ETIMEDOUT` is
#: 116 there and `EILSEQ` 138, where a Linux host would read other names.
DEVICE_ERRNO_NAMES = {
    1: "EPERM",
    2: "ENOENT",
    3: "ESRCH",
    4: "EINTR",
    5: "EIO",
    6: "ENXIO",
    7: "E2BIG",
    8: "ENOEXEC",
    9: "EBADF",
    10: "ECHILD",
    11: "EAGAIN",
    12: "ENOMEM",
    13: "EACCES",
    14: "EFAULT",
    15: "ENOTBLK",
    16: "EBUSY",
    17: "EEXIST",
    18: "EXDEV",
    19: "ENODEV",
    20: "ENOTDIR",
    21: "EISDIR",
    22: "EINVAL",
    23: "ENFILE",
    24: "EMFILE",
    25: "ENOTTY",
    26: "ETXTBSY",
    27: "EFBIG",
    28: "ENOSPC",
    29: "ESPIPE",
    30: "EROFS",
    31: "EMLINK",
    32: "EPIPE",
    33: "EDOM",
    34: "ERANGE",
    35: "ENOMSG",
    36: "EIDRM",
    37: "ECHRNG",
    38: "EL2NSYNC",
    39: "EL3HLT",
    40: "EL3RST",
    41: "ELNRNG",
    42: "EUNATCH",
    43: "ENOCSI",
    44: "EL2HLT",
    45: "EDEADLK",
    46: "ENOLCK",
    50: "EBADE",
    51: "EBADR",
    52: "EXFULL",
    53: "ENOANO",
    54: "EBADRQC",
    55: "EBADSLT",
    56: "EDEADLOCK",
    57: "EBFONT",
    60: "ENOSTR",
    61: "ENODATA",
    62: "ETIME",
    63: "ENOSR",
    64: "ENONET",
    65: "ENOPKG",
    66: "EREMOTE",
    67: "ENOLINK",
    68: "EADV",
    69: "ESRMNT",
    70: "ECOMM",
    71: "EPROTO",
    74: "EMULTIHOP",
    75: "ELBIN",
    76: "EDOTDOT",
    77: "EBADMSG",
    79: "EFTYPE",
    80: "ENOTUNIQ",
    81: "EBADFD",
    82: "EREMCHG",
    83: "ELIBACC",
    84: "ELIBBAD",
    85: "ELIBSCN",
    86: "ELIBMAX",
    87: "ELIBEXEC",
    88: "ENOSYS",
    89: "ENMFILE",
    90: "ENOTEMPTY",
    91: "ENAMETOOLONG",
    92: "ELOOP",
    95: "EOPNOTSUPP",
    96: "EPFNOSUPPORT",
    104: "ECONNRESET",
    105: "ENOBUFS",
    106: "EAFNOSUPPORT",
    107: "EPROTOTYPE",
    108: "ENOTSOCK",
    109: "ENOPROTOOPT",
    110: "ESHUTDOWN",
    111: "ECONNREFUSED",
    112: "EADDRINUSE",
    113: "ECONNABORTED",
    114: "ENETUNREACH",
    115: "ENETDOWN",
    116: "ETIMEDOUT",
    117: "EHOSTDOWN",
    118: "EHOSTUNREACH",
    119: "EINPROGRESS",
    120: "EALREADY",
    121: "EDESTADDRREQ",
    122: "EMSGSIZE",
    123: "EPROTONOSUPPORT",
    124: "ESOCKTNOSUPPORT",
    125: "EADDRNOTAVAIL",
    126: "ENETRESET",
    127: "EISCONN",
    128: "ENOTCONN",
    129: "ETOOMANYREFS",
    130: "EPROCLIM",
    131: "EUSERS",
    132: "EDQUOT",
    133: "ESTALE",
    134: "ENOTSUP",
    135: "ENOMEDIUM",
    136: "ENOSHARE",
    137: "ECASECLASH",
    138: "EILSEQ",
    139: "EOVERFLOW",
    140: "ECANCELED",
    141: "ENOTRECOVERABLE",
    142: "EOWNERDEAD",
    143: "ESTRPIPE",
}


def errno_name(code: int) -> str:
    """The name of a device errno in the device's own numbering, the number
    as text where it has none."""
    return DEVICE_ERRNO_NAMES.get(int(code), str(code))


def host_errno_text(code: int) -> str:
    """An errno of this host, as libnxs returns one, the way the tool names
    it: `errno ENOENT (2)`."""
    return f"errno {errno.errorcode.get(int(code), str(code))} ({int(code)})"


def host_errno_fact(code: int) -> str:
    """An errno of this host in words, then its name: `no such file or
    directory, errno ENOENT (2)`."""
    words = os.strerror(int(code))
    return f"{words[:1].lower()}{words[1:]}, {host_errno_text(code)}"


#: The cause the executor brackets on a step that took its resource down and carries no reason:
#: the code, which libnxs names on the platform that built it, `errno EBADMSG (74)`, or bare.
_BARE_CODE = re.compile(r"^errno (?:\w+ \()?(?P<code>\d+)\)?$")


def failure_tail(cause) -> str:
    """The tail a failed step's line takes from the executor's cause:
    `: no such file or directory, errno ENOENT (2)` for a bare code,
    `: <reason>` for a runner's refusal, none for no cause."""
    if not cause:
        return ""
    if (m := _BARE_CODE.match(cause)) is not None:
        return ": " + host_errno_fact(int(m["code"]))
    return f": {cause}"


ERRNO_EEXIST = 17

# Device libc numbering, not the host's: a mag solve answers EAGAIN when the
# cloud is insufficient, and leaves the collection open to retry.
ERRNO_EAGAIN = 11

ERRNO_ENOENT = 2

ERRNO_EINVAL = 22

ERRNO_ENODATA = 61

ERRNO_ECANCELED = 140

# A measure error's: a data-ready line that never rose, or a transfer the peripheral never finished.
ERRNO_ETIMEDOUT = 116

# An image of another format than the pod runs, at LOAD, at the store and at a socket's peek, or an
# NXS Hub, graph or module image offered to the store.
ERRNO_ENOTSUP = 134

# A socket's peek on an image that does not parse.
ERRNO_EBADF = 9

# Raised at the I2C claim sites too (a mode readback that does not echo the
# write means the session is held), which never see a CMD_ERROR value.
ERRNO_EBUSY = 16

def exc_detail(exc: BaseException) -> str:
    """`str(exc)`, or the type name when that is empty (a bare `ImportError()`
    stringifies to "")."""
    return str(exc) or type(exc).__name__

def import_failure_detail(exc: BaseException, path: str) -> str:
    """`str(exc)` plus the file:line it happened at, running the traceback to
    the last frame in `path`."""
    import traceback
    detail = f"{type(exc).__name__}: {exc}"
    # A SyntaxError from a module the personality imports carries that module's
    # position, not the personality's; trust it only when the files match.
    line = (exc.lineno if isinstance(exc, SyntaxError) and exc.filename == path
            else None)
    if line is None:
        for frame in reversed(traceback.extract_tb(exc.__traceback__)):
            if frame.filename == path:
                line = frame.lineno
                break
    return f"{detail} (line {line})" if line else detail

def err_reason(code: int, reasons=None) -> str:
    """Human-readable reason for a device errno, defaulting to the
    store vocabulary."""
    return (reasons or STORE_ERR_REASON).get(code, f"device error code {code}")

def op_error_name(code: int) -> str:
    """The `ERROR_CODE` byte as `TIMEOUT (17)`, or `device code (N)` for
    a personality-defined value."""
    name = OpErrors.OpErrorCode._NAMES.get(code)
    return f"{name} ({code})" if name else f"device code ({code})"


#: The firmware step's and the client's return for an NXS Pod whose header reads as no host interface this
#: nxs updates (`EPROTONOSUPPORT`): no probe ran, and no second run changes it.
FOREIGN_LAYOUT = -errno.EPROTONOSUPPORT
#: The firmware step's and the client's return for the camera door of a release 1.2 NXS Pod and
#: nothing else (`I2cPod::WRONG_DOOR`): the pod door one address below takes the push, so the
#: declaration names the wrong door.
WRONG_DOOR = -errno.EDESTADDRREQ
#: The host push's verdict for an NXS Pod that answers another build after the push, its bootloader's
#: revert among them (`push_verdict`). The library's firmware step refuses the same pod
#: (`PodBlock::read_booted`) and pushes it no more while it answers that build.
OLD_BUILD = -errno.ENOEXEC
#: The next step of an NXS Pod no push brings to the release: its bootloader and application written
#: over a debug probe, which no bootloader refuses.
REFLASH = "reflash the release's bootloader and application over a debug probe"


@dataclass(frozen=True)
class FirmwareRefusal:
    """A firmware step's return that no second run changes."""

    #: What the NXS Pod is, after its name and a colon.
    fact: str
    #: The one next command.
    step: str


#: The declaration's row that names an NXS Pod's door, under its node `{node}`.
_ADDRESS_ROW = "nodes.{node}.parameters.address"
#: The firmware step's refusals by return. `nxs <pod> run firmware` and compose's pods step print each
#: as `firmware_refusal` words it for the same return, from the client's return (`CLIENT_REFUSALS`) or
#: the push's verdict (`push_verdict`).
FIRMWARE_REFUSALS: Mapping[int, FirmwareRefusal] = {
    FOREIGN_LAYOUT: FirmwareRefusal("no push reaches it (its header reads as no NXS Pod this nxs updates)", REFLASH),
    # Where a declaration names the pod: node `{node}`'s row with its pod door `{door}`, since `nxs generate`
    # keeps an existing declaration. Where none does, the door's own fact (`firmware_refusal`).
    WRONG_DOOR: FirmwareRefusal("declared at the camera door of a release 1.2 NXS Pod, not at its NXS Pod door",
                                _ADDRESS_ROW + ": {door}"),
    # Any build other than the pushed one, `{build}`: its bootloader boots it again over a second push.
    OLD_BUILD: FirmwareRefusal("the push did not take: the NXS Pod answers {build}", REFLASH),
}
#: The refusals the library's client returns itself, before a write. A push the NXS Pod did not take
#: is no return of the client's: its verdict tells it.
CLIENT_REFUSALS = (FOREIGN_LAYOUT, WRONG_DOOR)


def key_refusal(takes: str, signed: str) -> FirmwareRefusal:
    """A push refused before a byte for its key: the NXS Pod's bootloader takes the `takes` key and the image
    is signed with the `signed` key, each by kind, development or release. A development bootloader takes
    the release's own over a debug probe, and a release bootloader takes the release's image."""
    return FirmwareRefusal(f"its bootloader takes the {takes} key, and the image is signed with the {signed} key",
                           REFLASH if takes == "development" else "nxs install")


def pod_door(camera_door: int) -> int:
    """The NXS Pod door of the release 1.2 NXS Pod whose camera door is at
    `camera_door`: one address below, by this release's devices rule."""
    return camera_door - (int(NxsDevices.RBDevice.NXS_CAM) - int(NxsDevices.RBDevice.NXS))


#: The flags that spell the address a command reaches (`nxs -a`).
_ADDRESS_FLAGS = ("-a", "--addr")


def _spells(word: str, address: int) -> bool:
    """Whether `word` spells `address`, in any base the tool reads."""
    try:
        return int(word, 0) == address
    except ValueError:
        return False


def pod_door_line(camera_door: int, argv: Optional[Sequence[str]] = None) -> str:
    """The next line of a refusal at `camera_door`, the camera door of a
    release 1.2 NXS Pod no declaration names there: the command the person
    typed (`argv`, the process's own where None) with the address that
    spells the camera door moved to its NXS Pod door. A command that spells
    no such address reached the door through a declaration's row: that row,
    with the NXS Pod door to write."""
    door = f"{pod_door(camera_door):#04x}"
    words = list(sys.argv if argv is None else argv)[1:]
    for at, word in enumerate(words):
        joined = next((flag for flag in ("--addr=", "-a") if word.startswith(flag) and word != "-a"), None)
        if word in _ADDRESS_FLAGS and at + 1 < len(words) and _spells(words[at + 1], camera_door):
            words[at + 1] = door
        elif joined is not None and _spells(word[len(joined):], camera_door):
            words[at] = joined + door
        else:
            continue
        return f"nxs {shlex.join(words)}"
    return FIRMWARE_REFUSALS[WRONG_DOOR].step.format(node="<nxs-pod>", door=door)


def firmware_refusal(code: Optional[int], pod: Optional[str] = None, address: Optional[int] = None,
                     key: Optional[str] = None, build: Optional[str] = None,
                     door: Optional[int] = None, reached: Optional[int] = None) -> Optional[FirmwareRefusal]:
    """The firmware step's refusal for its return `code` as every path
    prints it, None for a return that is none of the step's refusals. The
    wrong door's next line mends the declaration where one names the NXS
    Pod (`pod`, its node, at `address`, the camera door its `address` row
    gives it): the row with the pod door one address below, since `nxs
    generate` keeps an existing declaration. Where none does, the fact is
    the camera door's own at `door`, the address it straps as the declaration
    gives it (`pod_source.camera_door_at`), and the next line the command
    typed at the NXS Pod door (`pod_door_line`). Where the declaration gives
    none, the fact names the address a command reached the door at
    (`reached`), and the next line is the row with no value. A push not
    taken states the build the NXS Pod answers (`build`), or where another
    key than the production key signed its image (`key`, its KEYHASH in
    hex, where the path holds the image) that key: a released
    NXS Pod's bootloader boots the build it held. That one's next command
    is `nxs install`, which brings the release's own image, where a second
    compose would push the same key again."""
    refused = FIRMWARE_REFUSALS.get(code)
    if code == WRONG_DOOR:
        return _wrong_door(refused, pod, address, door, reached)
    if code == OLD_BUILD:
        return _not_taken(refused, key, build)
    return refused


def _wrong_door(refused: FirmwareRefusal, pod: Optional[str], address: Optional[int], door: Optional[int],
                reached: Optional[int]) -> FirmwareRefusal:
    """The wrong door's refusal (`firmware_refusal`): mended in the row of the declaration that names the NXS
    Pod, else the camera door's own at `door`, else the address a command `reached` it at."""
    if pod is not None and address is not None:
        return FirmwareRefusal(refused.fact, refused.step.format(node=pod, door=f"{pod_door(address):#04x}"))
    if door is not None:
        return FirmwareRefusal(f"the camera door @{door:#04x} is a release 1.2 NXS Pod's, whose NXS Pod door is "
                               f"{pod_door(door):#04x}", pod_door_line(door))
    if reached is not None:
        return FirmwareRefusal(f"the camera door @{reached:#04x} is a release 1.2 NXS Pod's",
                               _ADDRESS_ROW.format(node="<nxs-pod>"))
    return FirmwareRefusal(refused.fact, refused.step.format(node="<nxs-pod>", door="<its NXS Pod door>"))


def _not_taken(refused: FirmwareRefusal, key: Optional[str], build: Optional[str]) -> FirmwareRefusal:
    """A push not taken (`firmware_refusal`): the other key that signed its image, else the build the NXS Pod
    answers."""
    if key is not None:
        return FirmwareRefusal(f"the push did not take: the image's signing key ({key[:16]}…) is not the "
                               f"production key, the only key a released NXS Pod's bootloader takes", "nxs install")
    return FirmwareRefusal(refused.fact.format(build=build or "another build than the pushed one"), refused.step)
