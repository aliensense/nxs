"""What firmware a device runs: the release it serves, the version floor this tool drives, and the verdict on a push."""

import enum
import os
import re
import time
from typing import NamedTuple, Optional

from nxs._generated_constants import NxsDriverImage, NxsMap
from nxs import release_1_2_0
from nxs.version import (RELEASE, RELEASE_VALUE, earlier_interface_text, is_earlier_interface, is_later_release,
                         parse_device_version, reads_release, release_parts, release_text)


class Skew(enum.Enum):
    """How a device's release differs from the one this nxs speaks."""

    EARLIER = "earlier"  # an earlier interface, the one `nxs compose` upgrades
    OTHER = "other"  # another MAJOR, which no nxs of this MAJOR reads or upgrades
    UNREAD = "unread"  # the release did not read


class Mismatch(NamedTuple):
    """The contract mismatch of one `RELEASE` read: its verdict and the line a caller prints."""

    skew: Skew
    text: str


def contract_mismatch(transport, *, unreadable_is_skew: bool = False) -> Optional[str]:
    """None when the device runs a release this SDK reads, else the one-line
    description of the mismatch: `contract_verdict`'s text."""
    verdict = contract_verdict(transport, unreadable_is_skew=unreadable_is_skew)
    return None if verdict is None else verdict.text


def contract_verdict(transport, *, unreadable_is_skew: bool = False) -> Optional[Mismatch]:
    """None when the device runs a release this SDK reads, its MAJOR at any
    MINOR (`RELEASE`, Interface Description §2), or serves none, else the
    skew and its one-line description, from one read of the release. Pass
    `unreadable_is_skew=True` before mutating."""
    reader = getattr(transport, "release", None)
    if reader is None:
        return None                 # serves no release, like Cyphal
    try:
        ver = reader()
    except NotImplementedError:
        return None
    except (OSError, RuntimeError) as e:
        if unreadable_is_skew:
            return Mismatch(Skew.UNREAD, f"could not read the device's release ({e})")
        return None
    if ver is None:
        return None
    if is_earlier_interface(ver):
        return Mismatch(Skew.EARLIER, f"device speaks the host interface of {earlier_interface_text(ver)}; this "
                                      f"nxs speaks release {RELEASE}, and nxs compose upgrades the device")
    if reads_release(ver, RELEASE_VALUE):
        return None
    return Mismatch(Skew.OTHER, f"device speaks the host interface of release {release_text(ver)}; this nxs "
                                f"speaks release {release_parts(RELEASE_VALUE)[0]}.x only")


def kept_firmware(transport, pin: Optional[str]) -> Optional[str]:
    """The line for a pod that runs a later release of this nxs's MAJOR
    than this nxs and than `pin`: a tool reads it and never flashes it
    down. None for any other pod, or one that serves no release."""
    try:
        release = transport.release()
    except (OSError, RuntimeError, NotImplementedError):
        return None
    if release is None or not is_later_release(release, RELEASE_VALUE):
        return None
    if (want := parse_device_version(pin)) is not None and want >= release_parts(release):
        return None
    return f"runs release {release_text(release)}, later than this nxs: its firmware stays"

# The oldest firmware this wheel drives: the release the compiler's image
# format arrived with, the format's MAJOR.MINOR. Older pods are refused
# with the push that ends the mismatch; the asset is the release's
# production-signed firmware. An NXS Module takes no push from this nxs,
# so the floor judges no Module's version.
MIN_FIRMWARE = f"{NxsDriverImage.NXS_MAJOR}.{NxsDriverImage.NXS_MINOR}.0"

MIN_FIRMWARE_ASSET = f"nxs-v{MIN_FIRMWARE}-firmware.bin"


class Release120Methods:
    """The base of `NxsClient` that answers a method release 1.2.0's
    client held and this one does not, a row `nxs.client.NxsClient.<name>`
    of `release_1_2_0.LEFT`: its successor, else its retired line."""

    def __getattr__(self, name: str):
        plain = f"{type(self).__name__!r} object has no attribute {name!r}"
        return getattr(self, release_1_2_0.answer(f"nxs.client.NxsClient.{name}", plain))

_ASSET_NAME = re.compile(r"^nxs-v(\d+)\.(\d+)\.(\d+)(?:-rc(\d+))?-firmware\.bin$")


def push_fw_asset(store: Optional[str] = None) -> str:
    """The firmware file the refusal tells the operator to push: the newest
    release image in the assets store (`nxs install` fills it) by
    its release name, else the newest signed image the store carries under
    another name by its header version, else the path the current
    release's image takes there."""
    from nxs.personality.declared_firmware import FIRMWARE_DIR
    store = store or FIRMWARE_DIR
    found = []
    signed = []
    for name in _store_names(store):
        m = _ASSET_NAME.match(name)
        if m:
            found.append((_release_key(m), name))
        elif name.endswith(".bin"):
            _add_signed(signed, store, name)
    if found or signed:
        return os.path.join(store, max(found or signed)[1])
    return os.path.join(store, MIN_FIRMWARE_ASSET)


def _store_names(store: str) -> list:
    """The file names in the assets store, none where it cannot be listed."""
    try:
        return os.listdir(store)
    except OSError:
        return []


def _release_key(m: "re.Match") -> tuple:
    """A release asset's order: its version, a release above its candidates."""
    major, minor, patch, rc = m.groups()
    return (int(major), int(minor), int(patch), 1 if rc is None else 0,
            int(rc or 0))


def _add_signed(signed: list, store: str, name: str) -> None:
    """Add a signed image of another name by its header version; one that
    cannot be read is passed over."""
    from nxs.personality.declared_firmware import read_image_version
    try:
        signed.append((read_image_version(os.path.join(store, name)), name))
    except (OSError, ValueError):
        return

def is_nxs_module(transport) -> bool:
    """Whether the device reads `MODULE_KIND` 4, an NXS Module, whose
    firmware this nxs neither pushes nor judges. A transport that serves no
    kind (Cyphal) or fails the read is no Module: what runs next fails on
    its own terms."""
    reader = getattr(transport, "read_module_kind", None)
    if reader is None:
        return False
    try:
        return reader() == NxsMap.ModuleKind.MODULE
    except (OSError, RuntimeError):
        return False

class FirmwareTooOld(RuntimeError):
    """The pod runs firmware older than `MIN_FIRMWARE`; the message is the
    refusal line, ending in the `run firmware` command."""

def parse_fw_identity(identity) -> Optional[tuple]:
    """The `(major, minor, patch)` a firmware identity proves: a `git
    describe` build identity (`v1.0.1-4-g87fdf5b` → (1, 0, 1)) or the
    legacy `MAJOR.MINOR` pair. None for an identity that proves nothing (a
    prerelease tag, a bare SHA, no identity)."""
    from nxs.version import parse_device_version
    return parse_device_version(identity) if identity else None

def read_firmware_version(transport) -> Optional[tuple]:
    """The `(major, minor, 0)` a pod states as its own firmware version,
    or None when it serves none. This is the version the application was
    built as, which a release tag matches; the build identity beside it
    names the commit, and on a build between tags describes off the
    earlier one."""
    try:
        pair = transport.read_fw_version_pair()
    except (AttributeError, Exception):
        return None
    if not pair or not pair[0]:
        return None
    return (int(pair[0]), int(pair[1]), 0)

def firmware_too_old(transport, target: str = "<target>") -> Optional[str]:
    """None when the pod runs `MIN_FIRMWARE` or newer, proves no version
    to judge by, or is an NXS Module, else the refusal line. `target` is the pod as
    the operator addresses it on the command line. The verdict takes the
    higher of what the pod states and what its identity proves: a
    development build carries the version it was built as and an identity
    described from the previous tag, and refusing it would strand the
    bench deployment path between releases."""
    if is_nxs_module(transport):
        return None
    identity = read_identity(transport)
    proven = [v for v in (read_firmware_version(transport),
                          parse_fw_identity(identity)) if v is not None]
    if not proven:
        return None
    ver = max(proven)
    from nxs.version import parse_version
    if ver >= parse_version(MIN_FIRMWARE):
        return None
    return (f"NXS Pod runs firmware {identity}; this nxs needs v{MIN_FIRMWARE} "
            f"or newer — push it: nxs {target} run firmware {push_fw_asset()}")

def require_firmware(transport, target: str = "<target>") -> None:
    """Refuse a pod older than `MIN_FIRMWARE`: raises `FirmwareTooOld`
    carrying the refusal line. A pod serving no readable identity passes,
    like the contract gate; the command then fails on its own terms."""
    line = firmware_too_old(transport, target)
    if line is not None:
        raise FirmwareTooOld(line)

# One wait for the device to come back after a firmware swap: the reboot,
# the MCUboot swap (several seconds), and the new image's boot.
DFU_REBOOT_TIMEOUT_S = 30.0

def await_reachable(transport, timeout_s: float, poll_s: float = 0.5) -> bool:
    """Poll `probe()` until the device answers or `timeout_s` elapses. A dead
    bus raises rather than answering False."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            if transport.probe():
                return True
        except Exception:
            pass
        time.sleep(poll_s)
    return False

def read_identity(transport):
    """The device's build identity (`git describe`, or "MAJOR.MINOR" on
    older firmware); None when the transport does not serve one."""
    try:
        return transport.read_fw_version()
    except Exception:
        return None

def update_verdict(before, after, pushed_version, confirmed=None, pushed_identity=None,
                   next_step=None):
    """What a push achieved, from the identities read either side of it, as
    `(ok, line)`. When `pushed_identity` is known the device serving it
    afterwards is the proof; `confirmed` False proves it is running. A
    device that answers any other build than the pushed one did not take
    the push: the one fact every path prints (`firmware_refusal`).
    `next_step` is release 1.2.0's parameter, taken and ignored: the line
    names no next step."""
    from nxs.personality.device_errors import OLD_BUILD, firmware_refusal
    from nxs.version import device_runs, parse_version
    if after is None:
        return False, "✗ the device answers but reports no firmware version"
    not_taken = f"✗ {firmware_refusal(OLD_BUILD, build=after).fact}"
    if pushed_identity is not None:
        return _identity_verdict(before, after, confirmed, pushed_identity, not_taken)
    # Without an identity in the image, a boot into another version than the pushed one is a push
    # not taken, whatever else changed. TEST proves a new image runs where the identity proves no version.
    runs = device_runs(after, parse_version(pushed_version.split("+", 1)[0]))
    if runs is False:
        return False, not_taken
    if confirmed is False:
        return True, f"✓ updated: {before or 'unknown'} → {after} (running in TEST until confirmed)"
    if before == after and not runs:
        return False, not_taken
    if before != after:
        return True, f"✓ updated: {before or 'unknown'} → {after}"
    return True, f"✓ unchanged: the device already ran {after}"

def _identity_verdict(before, after, confirmed, pushed_identity, not_taken):
    """The verdict where the pushed image's identity is known: the device
    must serve it. `confirmed` only annotates a verdict that already
    matches. `not_taken` is the line of a push the device did not take."""
    if after != pushed_identity:
        return False, not_taken
    test = " (running in TEST until confirmed)" if confirmed is False else ""
    if before != after:
        return True, f"✓ updated: {before or 'unknown'} → {after}{test}"
    return True, f"✓ unchanged: the device already ran {after}{test}"

def push_and_verify(transport, bin_path, pushed_version, progress_cb=None, before=None):
    """Push an image, wait for the reboot, and judge what it achieved as
    `(ok, line, after)`, the return the client has always exported:
    `push_verdict` without its refusal. `before` is the identity already
    read for the downgrade check."""
    ok, line, after, _refused = push_verdict(transport, bin_path, pushed_version, progress_cb, before)
    return ok, line, after

def push_verdict(transport, bin_path, pushed_version, progress_cb=None, before=None):
    """Push an image, wait for the reboot, and judge what it achieved as
    `(ok, line, after, refused)`. `before` is the identity already read for
    the downgrade check. `refused` is the firmware step's refusal of a push
    the NXS Pod did not take, one it answers any other build than the
    pushed one after (`firmware_refusal`): the image's signing key where
    another key than the production key signed it, else the build the pod
    answers. None where `line` judges the push alone: one it took, and a
    pod that answers no build."""
    from nxs.personality import mcuboot_image
    from nxs.personality.device_errors import OLD_BUILD, firmware_refusal
    with open(bin_path, "rb") as fh:
        data = fh.read()
    pushed_identity = mcuboot_image.identity(data)
    # A released pod's bootloader takes the production key alone and boots
    # the image it held before: the key is the reason a push did not stay.
    foreign = mcuboot_image.foreign_key(data)
    if before is None:
        before = read_identity(transport)
    # The client's push returns once the pod is back from its reboot; the
    # wait here only covers a pod that took longer to answer than that.
    transport.push_image(bin_path, progress_cb=progress_cb)
    if not await_reachable(transport, DFU_REBOOT_TIMEOUT_S):
        return False, (f"✗ pushed {pushed_version}, but the device did not answer "
                       f"within {DFU_REBOOT_TIMEOUT_S:.0f} s — check the device log"), None, None
    after = read_identity(transport)
    ok, line = update_verdict(before, after, pushed_version, transport.read_fw_confirmed(), pushed_identity)
    not_taken = not ok and after is not None
    return ok, line, after, firmware_refusal(OLD_BUILD, key=foreign, build=after) if not_taken else None
