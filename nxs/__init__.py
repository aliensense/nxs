"""nxs: personality compiler, client SDK, and suite tooling for NXS. The top
level is the personality DSL, which a personality imports; the client is
`nxs.personality.client` and its registry `nxs.personality.transports`.
`Sample` here is the DSL's measure-loop return type; the decoded stream
sample `nxs.personality.transports.open_client(...).iter_samples()` yields
is `nxs.personality.client.Sample`."""

import importlib
import sys

from nxs import release_1_2_0 as _release_1_2_0
from nxs.version import VERSION as __version__  # noqa: F401

if _release_1_2_0.FINDER not in sys.meta_path:
    sys.meta_path.insert(0, _release_1_2_0.FINDER)

#: The personality DSL's names a personality imports from the top level, each with the module that holds it.
#: Each is imported on its first use (`__getattr__`), so `import nxs` runs no module a family carries.
_DSL = {"CamPersonality": "nxs.camera.dsl", "ClickPersonality": "nxs.personality.dsl.base",
        **dict.fromkeys(("CompiledDriver", "Sample"), "nxs.personality.dsl.compiled"),
        **dict.fromkeys(("I2cCommandClickPersonality", "StreamClickPersonality"), "nxs.sensor.stream"),
        **dict.fromkeys(("Model", "Port", "PortDirection", "PortType", "Show"), "nxs.personality.dsl.fields"),
        "RegisterClickPersonality": "nxs.personality.dsl.register",
        **dict.fromkeys(("I2cProfile", "SpiProfile"), "nxs.personality.profiles")}




def __getattr__(name: str):
    """A DSL name of `_DSL`, imported from its module on first use and kept. A name release 1.2.0's top
    level held that left raises its retired line (`nxs.release_1_2_0.LEFT`), any other missing name
    Python's own."""
    module = _DSL.get(name)
    if module is None:
        return globals()[_release_1_2_0.answer(f"nxs.{name}", f"module 'nxs' has no attribute {name!r}")]
    value = globals()[name] = getattr(importlib.import_module(module), name)
    return value


__all__ = sorted(_DSL)
