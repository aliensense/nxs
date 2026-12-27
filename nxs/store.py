# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The state store every layer reads: its directory, a store file landed
whole, the parse of a YAML file the tool wrote, a record's way into one and
back, a private file of the tool's own, a lock file opened in place, the run
directory and the lock a holder takes with its line, and this boot's id. The
store is `/var/lib/aliensense/cam` where that folder stands
(`has_shared_store`), else the operator's own `$XDG_STATE_HOME/nxs`. A
block's record, which a runner keeps between calls, lies on a tmpfs beside
it (`block_record`).

`<run>` is `run/` under the store. It exists with no unit running, so a
holder and a consumer started by hand lock there on a fresh boot. A holder
takes its lock exclusive and writes one line naming itself. A reader tries
the lock shared with no wait and reads that line only where the try fails
(`holder_of`), since a release leaves the line in the file. A claim's file is
its owner's alone, mode 0600 (`consumers.CLAIM_MODE`)."""

from __future__ import annotations

import contextlib
import dataclasses
import errno
import fcntl
import functools
import grp
import hashlib
import os
import pwd
import stat
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional, Tuple

import yaml

from nxs.finding import LockRefused

#: The root of a provisioned machine's shared store, which nxsd and the operator's shell share, and the store's
#: own folder in it. The folder says that the store stands (`has_shared_store`).
SYSTEM_STATE_DIR = "/var/lib/aliensense"
SHARED_DIR = "cam"
#: The one command that makes the shared store, the manual's (§3.2): the administrator's to run, never the tool's.
SHARED_STEP = "sudo install -d -m 2775 -o root -g i2c /var/lib/aliensense /var/lib/aliensense/cam"
BOOT_ID_PATH = "/proc/sys/kernel/random/boot_id"
#: The kinds of a boot file's record: the boot it names staged the bytes, or saw them land (`boot_file_landed`).
STAGED, LANDED = "staged", "landed"
#: The seconds the running boot has lasted, the first field.
UPTIME_PATH = "/proc/uptime"
#: What a refused lock file's fact says is wrong with it (`LockRefused`).
A_LINK = "the lock file is a link"
NOT_PLAIN = "the lock file is not a plain file"
LINKED_DIR = "the lock file's directory is a link or no directory"
#: The run directory's name under the state store.
RUN_DIR = "run"
#: The lock file under the run directory that the holder of the roots takes (`nxs.holder`), and its readers read.
HOLDER_LOCK = "holder.lock"
#: The bytes of a holder's line a reader reads at most.
LINE_MAX = 256
#: The mode of a lock file of the store, the owner's and the group's.
LOCK_MODE = 0o660
#: The tries a take makes past a reader's momentary shared lock (`holder_of`), and the seconds between two.
TAKE_TRIES, TAKE_PAUSE_S = 8, 0.001
#: Where a provisioned machine keeps the block records, a tmpfs every program shares (`runtime_dir`).
SHARED_RUNTIME_DIR = "/dev/shm/aliensense-cam"
#: The directory of the block records under the runtime directory, one file a block, `<port>.<block>`.
RECORD_DIR = "record"
#: A kept record's head: the boot's id at 0, the block's image CRC-32 at 16, the bytes kept at 20, the
#: bytes from 32 on.
RECORD_BOOT_ID, RECORD_IMAGE_CRC, RECORD_LEN, RECORD_HEAD = 0, 16, 20, 32
#: The most bytes a runner keeps as a block's record, `NXS_RECORD_LEN`.
RECORD_MAX = 128


def has_shared_store() -> bool:
    """Whether this machine has a shared store: the store's own folder, `/var/lib/aliensense/cam`, is a
    directory. `/var/lib/aliensense` alone is no store, since anybody makes it for anything. The machine's
    administrator makes the two, and the tool makes neither. A link to a directory counts as one, and no lock
    opens in it (`open_lock`). libnxs and the camera consumers ask the same (`FrameConsumer.h`)."""
    return os.path.isdir(os.path.join(SYSTEM_STATE_DIR, SHARED_DIR))


def shared_step() -> str:
    """The step that makes the shared store on this machine (`SHARED_STEP`). Beside a running nxsd it is one line of
    three commands: a running nxsd keeps its locks at home while the tool already reads the shared store, so it stops
    first, and where it does not stop nothing is made. It starts again whether or not the folder was made, so a
    machine with no group `i2c` is left as it was."""
    if not _service_runs():
        return SHARED_STEP

    return f"sudo systemctl stop nxsd && {{ {SHARED_STEP}; sudo systemctl start nxsd; }}"


def _service_runs() -> bool:
    """Whether systemd runs nxsd's unit. False on a machine with no such unit and on one with no systemd."""
    try:
        return subprocess.run(["systemctl", "is-active", "--quiet", "nxsd"], stderr=subprocess.DEVNULL).returncode == 0
    except OSError:
        return False


def group_step(path, right: int) -> Optional[str]:
    """The step that gives this user `right`, a bit of a group's rights (`stat.S_IRWXG`), on the directory
    `path`: into the group it belongs to and a new login, since a session keeps the groups it began with. None
    where the group is no way in: it lacks the right, it is root's, it is the own group of the person who owns
    the directory (`_own_group`), or it has no name."""
    try:
        held = os.stat(path)
        group = grp.getgrgid(held.st_gid).gr_name
    except (OSError, KeyError):
        return None
    if held.st_gid in (0, _own_group(held.st_uid)) or not held.st_mode & right:
        return None

    return f'sudo usermod -aG {group} "$USER", then log in again'


def _own_group(uid: int) -> Optional[int]:
    """The group the user `uid` logs in with, which a directory that user made by hand belongs to. None for a
    user of no name."""
    try:
        return pwd.getpwuid(uid).pw_gid
    except KeyError:
        return None


def home_dir() -> Path:
    """The operator's own store, `$XDG_STATE_HOME/nxs` (default `~/.local/state/nxs`): named, never made."""
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return Path(base) / "nxs"


def place() -> Path:
    """Where the state store stands or would stand (`state_dir`): named, never made."""
    return Path(SYSTEM_STATE_DIR) / SHARED_DIR if has_shared_store() else home_dir()


def state_dir() -> Path:
    """The state store: `/var/lib/aliensense/cam` where the machine has a
    shared store (`has_shared_store`), else the operator's own
    (`home_dir`), created owner-only where it is missing. A shared store
    this user cannot write is a PermissionError: a private store would hold
    a lock no other program sees."""
    if has_shared_store():
        kept = Path(SYSTEM_STATE_DIR) / SHARED_DIR
        if not os.access(kept, os.W_OK):
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(kept))
        return kept
    path = home_dir()
    if not path.is_dir():
        path.mkdir(parents=True, exist_ok=True)
        os.chmod(path, 0o700)
    return path


def roots_held() -> bool:
    """Whether a process holds the roots (`HOLDER_LOCK`), asked with no store made. A lock this user cannot read counts
    as held, since nxsd may hold it."""
    try:
        return holder_of(place() / RUN_DIR / HOLDER_LOCK) is not None
    except OSError:
        return True


@contextlib.contextmanager
def none_made() -> Iterator[None]:
    """The body run with no store made on a machine that has none: a lock it takes, as libnxs takes a bus's, lands in a
    folder that goes with it, since nobody else can hold a lock in a store that does not stand."""
    if has_shared_store() or home_dir().is_dir():
        yield
        return
    before = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory(prefix="nxs-") as aside:
        os.environ["XDG_STATE_HOME"] = aside
        try:
            yield
        finally:
            os.environ.pop("XDG_STATE_HOME")
            if before is not None:
                os.environ["XDG_STATE_HOME"] = before


def run_dir() -> Path:
    """`<store>/run`, made owner-only where it is missing."""
    path = state_dir() / RUN_DIR
    if not path.is_dir():
        path.mkdir(parents=True, exist_ok=True)
        os.chmod(path, 0o700)
    return path


def ensure_dir(path: Path) -> Path:
    """Make `path` and its parents where missing: `path`."""
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_store_file(path: Path, data) -> None:
    """Land a store file whole: a private temporary beside the target,
    renamed over it, readable and writable to the owner and the group. A
    file another user wrote is replaced, never opened. `data` is text or
    bytes. A file this user cannot replace raises `PermissionError`."""
    ensure_dir(path.parent)
    fd, staged = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data.encode("utf-8") if isinstance(data, str) else data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(staged, stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o664)
        os.replace(staged, path)
    except BaseException:
        Path(staged).unlink(missing_ok=True)
        raise


def load_yaml(stream) -> Any:
    """The document of a YAML file the tool reads, `stream` its text or the
    file open for reading: parsed by libyaml where PyYAML carries it
    (`yaml.CSafeLoader`), else by PyYAML's own safe loader. A text libyaml
    refuses is parsed again by PyYAML's own loader, whose error text a
    person reads.

    Raises:
        yaml.YAMLError: The text does not parse, worded by PyYAML's own loader.
    """
    text = stream if isinstance(stream, (str, bytes)) else stream.read()
    fast = getattr(yaml, "CSafeLoader", None)
    if fast is not None:
        try:
            return yaml.load(text, Loader=fast)
        except yaml.YAMLError:
            pass

    return yaml.load(text, Loader=yaml.SafeLoader)


def as_yaml(value: Any) -> Any:
    """`value` as YAML holds it: a dataclass as the mapping of its fields, a tuple as a list."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: as_yaml(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        return {key: as_yaml(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [as_yaml(item) for item in value]

    return value


def from_yaml(value: Any) -> Any:
    """`value` read back from YAML: each list as a tuple, each mapping's items read back the same."""
    if isinstance(value, dict):
        return {key: from_yaml(item) for key, item in value.items()}
    if isinstance(value, list):
        return tuple(from_yaml(item) for item in value)

    return value


def file_bytes(path, missing: Optional[bytes] = None) -> Optional[bytes]:
    """The bytes of the file at `path`: `missing` where none stands, None
    where it does not read."""
    try:
        return Path(path).read_bytes()
    except FileNotFoundError:
        return missing
    except OSError:
        return None


def open_private(path: str, flags: int = 0):
    """A file of the tool's own, opened without following a symlink and
    created for the owner and the group; a planted link at the name is
    refused. A file another user made keeps its mode, since only the owner
    may chmod."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | flags, 0o660)
    if os.fstat(fd).st_uid == os.getuid():
        os.fchmod(fd, 0o660)
    return os.fdopen(fd, "w")


def open_lock(path, mode: int = LOCK_MODE) -> int:
    """A lock file of the store, read and write: shared between processes
    and kept, so it is opened in place, never replaced. It opens by
    descriptor through the store's root and each directory below it in
    turn (`_open_lock_dirs`), following a link at none of their names nor
    at its own, and is created and kept at `mode`, the owner's and the
    group's by default. A file another user made keeps its mode. The descriptor, else
    `LockRefused` with the errno `libnxs` answers: ENOTDIR for a directory
    that is a link or no directory, ELOOP for a link at the file's name,
    EPERM for a file that is not regular or has more than one name, whose
    mode stays."""
    lock = os.fspath(path)
    parent, name = os.path.split(lock)
    directory = _open_lock_dirs(parent, lock)
    try:
        _refuse_irregular(name, directory, lock)
        fd = _open_in(name, directory, lock, mode)
    finally:
        os.close(directory)
    held = os.fstat(fd)
    if (what := _wrong_with(held)) is not None:
        os.close(fd)
        raise LockRefused(errno.EPERM, lock, what)
    if held.st_uid == os.getuid():
        os.fchmod(fd, mode)
    return fd


#: The words of a lock's holder that wrote no line yet, as libnxs says them (`CLAIM_NO_LINE`).
NO_LINE = "a process that wrote no line"


class Held(Exception):
    """A lock another process holds. `holder` is the line it wrote, empty where it wrote none yet."""

    def __init__(self, lock: str, holder: str) -> None:
        super().__init__(f"{lock}: held by {holder or NO_LINE}")
        self._holder = holder

    @property
    def holder(self) -> str:
        return self._holder


def take(path, line: str, mode: int = LOCK_MODE) -> int:
    """Take the lock file `path` exclusive, without waiting, and write
    `line` into it: the descriptor, which holds the lock until it closes.
    `Held` with the holder's line where another open of the file holds it
    past its tries (`_locked`), since a reader holds a free lock shared for
    a moment (`holder_of`). Where readers alone keep it, `Held` names no
    holder, never the line a holder that ended left. The file is made and
    kept at `mode` (`open_lock`)."""
    fd = open_lock(path, mode)
    try:
        holder = _locked(fd)
    except BaseException:
        os.close(fd)
        raise
    if holder is not None:
        os.close(fd)
        raise Held(os.fspath(path), holder)
    os.ftruncate(fd, 0)
    os.pwrite(fd, f"{line}\n".encode(), 0)
    return fd


def _locked(fd: int) -> Optional[str]:
    """Take the lock of `fd` exclusive with no wait, `TAKE_TRIES` tries a pause apart (`_tried`): None once it
    took, else the holder's line. A shared try tells readers from a holder: where readers alone kept it, the
    tries go one more round, and readers that keep it past that round leave the line empty."""
    for _ in range(2):
        if _tried(fd):
            return None
        if not _readers_alone(fd):
            return _line(fd)

    return ""


def _tried(fd: int) -> bool:
    """Whether the lock of `fd` takes exclusive within `TAKE_TRIES` tries a pause apart (`_pause`)."""
    for tried in range(1, TAKE_TRIES + 1):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if tried < TAKE_TRIES:
                _pause()

    return False


def _readers_alone(fd: int) -> bool:
    """Whether readers alone keep the lock of `fd`: a shared try takes it, then lets it go."""
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    fcntl.flock(fd, fcntl.LOCK_UN)

    return True


def _pause() -> None:
    """The wait between two tries of a take (`TAKE_PAUSE_S`)."""
    time.sleep(TAKE_PAUSE_S)


def holder_of(path, mode: int = LOCK_MODE) -> Optional[str]:
    """The line of the process that holds the lock file `path`, None where
    the lock is free or no file stands there. A free lock is tried shared
    for that moment, and a missing one is not made. The file is kept at
    `mode` (`open_lock`)."""
    if not Path(path).is_file():
        return None
    fd = open_lock(path, mode)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return _line(fd)
    finally:
        os.close(fd)
    return None


def boot_id() -> Optional[str]:
    """The kernel's id for this boot; None where the kernel publishes none."""
    try:
        return Path(BOOT_ID_PATH).read_text().strip() or None
    except OSError:
        return None


def runtime_dir() -> Optional[Path]:
    """The directory libnxs keeps the block records under, on a tmpfs:
    `/dev/shm/aliensense-cam` where the machine has a shared store
    (`has_shared_store`), else `$XDG_RUNTIME_DIR/nxs`; None where neither
    stands. Nothing is made."""
    if has_shared_store():
        return Path(SHARED_RUNTIME_DIR)
    base = os.environ.get("XDG_RUNTIME_DIR")
    return Path(base) / "nxs" if base else None


def block_record(port: str, block: int, image_crc: int) -> Optional[bytes]:
    """The bytes a runner keeps as block `block`'s record of the port
    `port`, `<runtime>/record/<port>.<block>`, as libnxs reads them. None
    for no record, one that does not read, and one of another boot or of
    another image of the block's than `image_crc`, which describes a device
    that may since have been reset or reflashed."""
    base = runtime_dir()
    kept = file_bytes(base / RECORD_DIR / f"{port}.{int(block)}") if base is not None else None
    if kept is None or not _kept_here(kept, image_crc):
        return None
    return kept[RECORD_HEAD:RECORD_HEAD + kept[RECORD_LEN]]


def _kept_here(kept: bytes, image_crc: int) -> bool:
    """Whether the record `kept` is whole, of this boot and of the image of CRC-32 `image_crc`."""
    boot = _boot_bytes()
    return (len(kept) >= RECORD_HEAD and kept[RECORD_LEN] <= RECORD_MAX and boot is not None
            and kept[RECORD_BOOT_ID:RECORD_IMAGE_CRC] == boot
            and int.from_bytes(kept[RECORD_IMAGE_CRC:RECORD_LEN], "little") == int(image_crc))


def _boot_bytes() -> Optional[bytes]:
    """This boot's id as the 16 bytes a record's head holds, None where the kernel publishes none."""
    text = boot_id()
    try:
        return uuid.UUID(text).bytes if text is not None else None
    except ValueError:
        return None


def boot_file_written(path, data: bytes, kind: str) -> None:
    """Record that this boot staged `data` as the boot file at `path` for
    `STAGED`, or saw it land for `LANDED`: the boot's id, the bytes'
    digest and the kind under the store's `boot-files/`, landed whole
    (`write_store_file`), which a step of the wall clock cannot move."""
    write_store_file(_boot_marker(path), f"{boot_id() or ''} {_digest(data)} {kind}\n")


def boot_file_landed(path, digest: str) -> None:
    """Record that this boot saw the bytes of sha256 `digest` land as the
    boot file at `path`, as a root step that installs them answers done."""
    write_store_file(_boot_marker(path), f"{boot_id() or ''} {digest} {LANDED}\n")


def boot_file_boot(path, data: bytes) -> Optional[Tuple[str, bool]]:
    """The id of the boot whose record of `data` as the boot file at `path`
    the tool wrote, and whether it saw the bytes land then; None where it
    recorded none, or where the file holds other bytes than the record
    names, written by another hand since. A record of two fields, as an
    earlier release writes it, is a stage's."""
    try:
        fields = _boot_marker(path).read_text().split()
    except OSError:
        return None
    if len(fields) not in (2, 3) or fields[1] != _digest(data):
        return None
    return fields[0], fields[2:] == [LANDED]


def boot_started() -> Optional[float]:
    """When the running boot began, in seconds since the epoch on the wall
    clock; None where the kernel publishes no uptime."""
    try:
        uptime = float(Path(UPTIME_PATH).read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None
    return time.time() - uptime


def _line(fd: int) -> str:
    """The line a lock file holds, without its newline."""
    return os.pread(fd, LINE_MAX, 0).decode(errors="replace").strip()


def _open_lock_dirs(parent: str, lock: str) -> int:
    """Directory `parent` of lock file `lock` by descriptor: the store's
    root first where the lock lies in the store (`_store_root`), then each
    directory below it relative to the one before, made where missing
    (`_sub_dir`). A link at the name of any of them is refused."""
    path = _store_root(parent)
    directory = _open_lock_dir(path, lock)
    for part in Path(parent).relative_to(path).parts:
        path = os.path.join(path, part)
        try:
            below = _sub_dir(part, directory, lock, path)
        finally:
            os.close(directory)
        directory = below
    return directory


def _store_root(parent: str) -> str:
    """The directory a lock file's path is opened from, `parent` its own
    directory: the store's root where `parent` lies in the store, else
    `parent` itself."""
    kept = state_dir()
    return str(kept) if Path(parent) == kept or kept in Path(parent).parents else parent


def _open_lock_dir(path: str, lock: str, directory: Optional[int] = None, name: Optional[str] = None) -> int:
    """Directory `path` of lock file `lock`'s path by descriptor, a link at
    its name refused; `name` is `path` relative to the open `directory`
    where one is given."""
    try:
        return os.open(name or path or ".", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
    except OSError as exc:
        # A link answers ELOOP on one system and ENOTDIR on another: one errno for both.
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise LockRefused(errno.ENOTDIR, lock, LINKED_DIR, path) from None
        raise


def _sub_dir(name: str, directory: int, lock: str, path: str) -> int:
    """Directory `name` in the open `directory`, at `path`, by descriptor,
    made where missing: a link at its name is refused and nothing is made
    through it."""
    with contextlib.suppress(FileExistsError):
        os.mkdir(name, dir_fd=directory)
    return _open_lock_dir(path, lock, directory, name)


def _refuse_irregular(name: str, directory: int, lock: str) -> None:
    """Refuse what stands at `name` in `directory` unless it is a regular file or nothing."""
    try:
        found = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return
    if stat.S_ISLNK(found.st_mode):
        raise LockRefused(errno.ELOOP, lock, A_LINK)
    if not stat.S_ISREG(found.st_mode):
        raise LockRefused(errno.EPERM, lock, NOT_PLAIN)


def _wrong_with(held: os.stat_result) -> Optional[str]:
    """What is wrong with the lock file `held` describes, None for nothing."""
    if not stat.S_ISREG(held.st_mode):
        return NOT_PLAIN
    # A second name is another file planted under the lock's: the owner's
    # fchmod would change that file's mode.
    if held.st_nlink != 1:
        return "the lock file has more than one name"
    return None


def _open_in(name: str, directory: int, lock: str, mode: int) -> int:
    """Lock file `name` in `directory` opened, created at `mode` where missing: a link
    planted after the check still fails the open."""
    opened = functools.partial(os.open, name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, mode, dir_fd=directory)
    try:
        try:
            return opened()
        except FileNotFoundError:
            # macOS answers ENOENT to one of two creates at once, and the other's file stands by then.
            return opened()
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise LockRefused(errno.ELOOP, lock, A_LINK) from None
        raise


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _boot_marker(path) -> Path:
    return state_dir() / "boot-files" / _digest(str(path).encode())[:32]


__all__ = ["A_LINK", "BOOT_ID_PATH", "Held", "LANDED", "LINE_MAX", "LINKED_DIR", "LOCK_MODE", "NOT_PLAIN", "NO_LINE",
           "RECORD_DIR", "RUN_DIR", "SHARED_RUNTIME_DIR", "STAGED", "SYSTEM_STATE_DIR", "UPTIME_PATH", "block_record",
           "boot_file_boot", "boot_file_landed", "boot_file_written", "boot_id", "boot_started", "ensure_dir",
           "file_bytes", "group_step", "has_shared_store", "holder_of", "home_dir", "load_yaml", "none_made", "place",
           "open_lock", "open_private", "roots_held", "run_dir", "runtime_dir", "shared_step", "state_dir",
           "take", "write_store_file"]
