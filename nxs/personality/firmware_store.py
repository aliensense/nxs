"""Firmware image store: the assets' firmware directory, a declaration version
pin resolved to a signed image by its MCUboot header version (never by
filename), and the image a schedule's flash step names by its build."""
import glob
import os
import zlib
from typing import List, Optional, Tuple

from nxs.personality.mcuboot_image import HEADER, IMAGE_MAGIC, identity
from nxs.version import parse_version

#: The assets' firmware store on a provisioned host.
FIRMWARE_DIR = "/opt/aliensense/firmware"
#: The name a schedule's flash step asks the owner's store by (`nxs_graph_env.find_image`).
FIRMWARE = "firmware"



def read_image_version(path: str) -> tuple:
    """(major, minor, revision) from the fixed MCUboot header of a signed
    image. Raises ValueError when the file is not an MCUboot image."""
    with open(path, "rb") as f:
        header = f.read(HEADER.size)
    if len(header) < HEADER.size:
        raise ValueError(f"{path}: too short for an MCUboot header")
    magic, _, _, _, _, _, major, minor, revision, _ = HEADER.unpack_from(header)
    if magic != IMAGE_MAGIC:
        raise ValueError(f"{path}: MCUboot magic mismatch "
                         f"(0x{magic:08X} != 0x{IMAGE_MAGIC:08X})")
    return major, minor, revision


def image_identity(path: str) -> Optional[str]:
    """The build identity a signed image carries (`vX.Y.Z-rcN`), None for
    an image that carries none."""
    with open(path, "rb") as f:
        return identity(f.read())


def _same_build(carried: Optional[str], wanted: Optional[str]) -> bool:
    """Whether an image's identity is the build `wanted` names, for choosing
    the image: `-dirty` marks the tree a build came from, so it tells no two
    apart here, and a bare tag names the build cut at it (`vX.Y.Z-0-g…`)."""
    strip = lambda name: name[:-len("-dirty")] if name and name.endswith("-dirty") else name
    if carried is not None and wanted is not None and strip(carried).startswith(wanted + "-0-g"):
        return True
    return strip(carried) == strip(wanted)


def runs_build(device: Optional[str], image: Optional[str]) -> bool:
    """Whether a pod serving the identity `device` runs the image carrying
    `image`: the same identity, and neither a `-dirty` build. A dirty
    identity names a working tree, not a build, so it never converges."""
    if device is None or image is None or device != image:
        return False
    return not device.endswith("-dirty")


class OtherBuild(FileNotFoundError):
    """The store holds images of the version a build names, each of another build: this release's assets
    are not installed."""


def _versioned(store_dir: str, pin: str) -> Tuple[List[str], List[str]]:
    """The images in `store_dir` whose header version equals `pin`, and each other image as a refusal names
    it with its version. An image whose header does not read is neither."""
    want = parse_version(pin)
    seen, matches = [], []
    for path in sorted(glob.glob(os.path.join(store_dir, "*.bin"))):
        try:
            version = read_image_version(path)
        except (OSError, ValueError):
            continue
        if version == want:
            matches.append(path)
        else:
            seen.append(f"{os.path.basename(path)} ({'.'.join(map(str, version))})")

    return matches, seen


def _of_build(built: List[Tuple[str, Optional[str]]], build: Optional[str]) -> Optional[str]:
    """The first of `built`, images with the build identity each carries, that carries `build`, else one
    that carries none; None for neither."""
    for wanted in (build, None):
        for path, carried in built:
            if _same_build(carried, wanted):
                return path

    return None


def find_image(store_dir: str, pin: str, build: Optional[str] = None) -> str:
    """Path of the image in `store_dir` whose header version equals `pin`.
    With `build`, the image carrying that build identity, else one carrying
    none: a release candidate's header carries the bare version, so only
    the identity tells two candidates apart. Raises FileNotFoundError,
    naming the store contents, when none matches, `OtherBuild` where the
    version's images all carry another build."""
    matches, seen = _versioned(store_dir, pin)
    if matches and build is None:
        return matches[0]
    built = [(path, image_identity(path)) for path in matches]
    if (path := _of_build(built, build)) is not None:
        return path
    if built:
        found = ", ".join(f"{os.path.basename(path)} ({carried})" for path, carried in built)
        raise OtherBuild(
            f"no image of {build} for firmware {pin} in {store_dir} (found: {found}) "
            f"— install this release's assets: nxs install")
    detail = ", ".join(seen) if seen else "no MCUboot images"
    raise FileNotFoundError(
        f"no image for firmware {pin} in {store_dir} (found: {detail})")


def firmware_image(crc: int, store: Optional[str] = None) -> Optional[bytes]:
    """The signed pod firmware in the assets' firmware store (`store`, else
    `FIRMWARE_DIR`) whose build has CRC-32 `crc`, as a schedule's flash step
    names it: the CRC of the `git describe` text the pod serves in
    `BUILD_INFO` once it runs the image. An image's build is the identity
    its banner carries (`mcuboot_image.identity`), the text the firmware
    serves. An image whose banner names none serves no build a step can
    name, so it matches no step: a pod reports the long describe text,
    never the bare version its MCUboot header carries. None when no image
    matches."""
    for path in sorted(glob.glob(os.path.join(store or FIRMWARE_DIR, "*.bin"))):
        try:
            read_image_version(path)
            with open(path, "rb") as fh:
                image = fh.read()
        except (OSError, ValueError):
            continue
        build = identity(image)
        if build is not None and zlib.crc32(build.encode("ascii")) == crc:
            return image
    return None
