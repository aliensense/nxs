# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The names the camera family's settle law writes, each an integer but the
stream description's (`STREAM_FACTS`), JSON values. A root
fact is read as `solved.facts`. A link fact is set at every end along its
link as one mapping, and on a lone head at the owner's connector member, the
NXS Pod's and the camera's ends. The owner's connector's names sit beside
the contract's attributes at its member, and its block stages them into the
rows named by the connector's name and a suffix. One function of
`nxs.camera.solve` writes each name."""

#: The root facts. `staged` is the caller's, 1 where unstated: 0 brings no head up. `owned` is 1
#: where the root's owner masters the bus of the block its connector takes, and on a lone head.
#: `flashed` is `owned` and the owner's `masters()`. `sync_up` is 1 where the declaration paces the
#: whole port and no link is left out.
STAGED, OWNED, FLASHED, SYNC_UP = "staged", "owned", "flashed", "sync_up"
ROOT_FACTS = (STAGED, OWNED, FLASHED, SYNC_UP)

#: The camera's MIPI lanes and data type in its mode.
HEAD_LANES, HEAD_DATA_TYPE = "head_lanes", "head_data_type"
#: The camera's line and frame periods at the line the port laws give, in ns.
LINE_NS, FRAME_NS = "line_ns", "frame_ns"
#: The frame length in lines, 0 where no rate law fixes the frame.
FRAME_LENGTH = "frame_length"
#: The rate in mfps, 0 for a mode's own. At a stream place `k` of the owner's connector it is also
#: the prefix of `rate_mfps<k>`, the place's link's rate with a 0 resolved to the mode's own rate.
RATE_MFPS = "rate_mfps"
#: The declared gain in mdB, absent where none is declared, and the exposure in us.
GAIN_MDB, EXPOSURE_US = "gain_mdb", "exposure_us"
#: 1 where the link's head takes its pulse.
PULSED = "pulsed"
#: The link's camera door, and the address the owner reaches the camera at.
DOOR, ADDRESS = "door", "address"
LINK_FACTS = (HEAD_LANES, HEAD_DATA_TYPE, LINE_NS, FRAME_NS, FRAME_LENGTH, RATE_MFPS, GAIN_MDB, EXPOSURE_US, PULSED,
              DOOR, ADDRESS)

#: The prefixes of a stream place `k` at the owner's connector: its virtual channel, its door, its
#: part and the address its node answers at, named `vc<k>`, `door<k>`, `part<k>` and `address<k>`.
STREAM_VC, STREAM_DOOR, STREAM_PART, STREAM_ADDRESS = "vc", "door", "part", "address"
#: The line and frame periods and the virtual channel of the camera whose stream rides the lowest channel.
TIMED_LINE_NS, TIMED_FRAME_NS, TIMED_VC = "timed_line_ns", "timed_frame_ns", "timed_vc"
#: 1 where a lost link of a pair of one kind takes the other's stream, at the NXS Hub's end of that connection.
STAND_IN = "stand_in"
CONNECTOR_FACTS = (STREAM_VC, STREAM_DOOR, STREAM_PART, STREAM_ADDRESS, TIMED_LINE_NS, TIMED_FRAME_NS, TIMED_VC,
                   STAND_IN)

#: The stream description's prefixes at a stream place `k` of the owner's connector, named
#: `compatible<k>`, `control<k>`, `formats<k>` and `mode<k>`: the sensor's compatible, how the owner
#: commands the camera (`CONTROLS`), the formats that can arrive there, a list of mappings of
#: `FORMAT_FIELDS`, and the name of the format the place runs. A place with no `vc<k>` holds a
#: declared link the composition leaves out.
STREAM_COMPATIBLE, STREAM_CONTROL, STREAM_FORMATS, STREAM_MODE = "compatible", "control", "formats", "mode"
STREAM_FACTS = (STREAM_COMPATIBLE, STREAM_CONTROL, STREAM_FORMATS, STREAM_MODE)
#: A place's control: through a door, an NXS Pod's or a camera door, or a bare head's passive node.
CONTROL_DOOR, CONTROL_PASSIVE = "door", "passive"
CONTROLS = (CONTROL_DOOR, CONTROL_PASSIVE)
#: One format's fields: its mode's name, its width, height and bits, its Bayer phase (a word of
#: `PIXEL_PHASES`), its top rate in fps and its longest exposure in us. A record leaves out a field
#: the camera states no value for: an absent phase is a part with no colour filter.
FORMAT_FIELDS = ("name", "width", "height", "bits", "phase", "fps_max", "exposure_max_us")

#: The suffixes of the owner's connector's rows, `<connector>_lanes` and `<connector>_rate`, and of
#: its timing inputs, `<connector>.line_time` and `<connector>.period`. A stream place's rows are
#: `<connector>.vc<k>`, `<connector>.door<k>` and `<connector>.part<k>`.
LANES_ROW, RATE_ROW = "_lanes", "_rate"
LINE_TIME_INPUT, PERIOD_INPUT = ".line_time", ".period"
