"""Apply-discovered per-pod state, kept out of the declaration: the serial
each pod without a pin last reported, applied firmware versions, and panel
hashes."""
import logging
import os
import time

import yaml

from nxs.suite.write import TextDumper

log = logging.getLogger("nxs.suite")


class SuiteState:
    """The state file: `{pods: {name: {serial, fw_version, build, panel_hash, click_crc, applied_at}}}`,
    `build` the build identity the pods step last proved the pod runs."""

    def __init__(self, path: str, pods: dict = None):
        self._path = path
        self._pods = pods or {}
        self._dirty = False

    @classmethod
    def load(cls, path: str) -> "SuiteState":
        from nxs import store

        try:
            with open(path, encoding="utf-8") as f:
                raw = store.load_yaml(f) or {}
        except FileNotFoundError:
            raw = {}  # normal first run
        except (OSError, yaml.YAMLError, UnicodeDecodeError) as e:
            # Any other unreadability degrades to no recorded state rather than a
            # traceback; the next compose records the serials again.
            log.warning("state file %s unreadable (%s); starting fresh", path, e)
            raw = {}
        if not isinstance(raw, dict):
            log.warning("state file %s is not a mapping; starting fresh", path)
            raw = {}
        pods = raw.get("pods", {})
        if not isinstance(pods, dict):
            pods = {}
        # Drop malformed entries (a hand-edited or corrupt file) rather
        # than crashing every later pod() caller.
        pods = {name: entry for name, entry in pods.items()
                 if isinstance(entry, dict)}
        return cls(path, pods)

    def save(self):
        """Atomic write (tmp + rename); a no-op unless something was recorded."""
        if not self._dirty:
            return
        directory = os.path.dirname(self._path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        tmp = self._path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            yaml.dump({"pods": self._pods}, f, Dumper=TextDumper, sort_keys=True)
        os.replace(tmp, self._path)
        self._dirty = False

    def pod(self, name: str) -> dict:
        """A copy of the pod's record; writes go through `record()`, which gates
        the save."""
        return dict(self._pods.get(name, {}))

    def record(self, name: str, **fields):
        entry = self._pods.setdefault(name, {})
        entry.update(fields)
        entry["applied_at"] = int(time.time())
        self._dirty = True

    def pod_names(self):
        """Names with a recorded entry (for orphan reporting and GC)."""
        return list(self._pods)

    def forget(self, name: str):
        if self._pods.pop(name, None) is not None:
            self._dirty = True

    @property
    def path(self) -> str:
        return self._path
