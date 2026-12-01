# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The camera family's public module (ADR 0047), the names a cam
personality and a camera law family import. The cam class, the run
parameters a cam personality stages and the actions a run performs, the
law-family protocol (the laws, the facts builders, the MIPI contract, the
family's records and their presence fields), the personality family's
names a camera reads, the record primitives among them, a link's frames
in a program without ROS (`frames`) and the encodings a frames stream may
carry (`ENCODINGS`). For the blocks and the laws of a
camera root: the slots and the schedule names (`slots`), the names the
settle law writes (`settled`), the interfaces a block's description
publishes (`PortLaws`, `PortProbe`, `OwnerFacts`, `OwnerPackage`,
`Addresses`, `Served`), the cameras this host holds as a block serves them
(`held_cameras`), a device no root reaches converged by them (`converge_held`), a root
as the laws read it (`PortView`), the owner's and the camera's blocks
(`OwnerBlock`, `CameraBlock`), an owner's plan of one connector
(`connector`) and a head's steps (`head_steps`). For a host's and a node's
programs: the delivery check a host's bring-up runs (`delivery`) and the
listener a frames output serves its consumers on (`listener`). For
`nxs generate`: the host connector a described device's cable reaches
(`cable_connector`). For an NXS Hub's pack: the address a bare head behind
it takes (`HOST_ADDRESS`) and its device class (`NxsHubDevice`). For the
`ros2` and `gstreamer` nodes: the build both share (`node_build`)."""

import importlib
from typing import Tuple

from nxs import discovery
from nxs.camera import delivery, laws, listener, node_build, slots
from nxs.camera.described import cable_connector
from nxs.camera.encodings import ENCODINGS
from nxs.camera.facts import SEN, Facts, MipiContract, expect, to_int, w
from nxs.camera.head import head as head_of
from nxs.camera.head_steps import POD, action_inputs, fills, programs
from nxs.camera.laws import FRAME_LAWS, ApplyLaw, CameraLaws, LawFamily, RegSpec, apply_law
from nxs.camera.frames import Frame, frames
from nxs.camera.owner_block import OwnerBlock
from nxs.camera.personalities import Personality, converge_held, held, install_hint
from nxs.camera.port import PortView, running_mode
from nxs.camera.port_laws import Addresses, OwnerFacts, OwnerPackage, Served
from nxs.camera.settled import (ADDRESS, DOOR, FLASHED, GAIN_MDB, HEAD_DATA_TYPE, HEAD_LANES, OWNED, PULSED, STAGED,
                                STAND_IN, SYNC_UP)
from nxs.personality import (CompiledDriver, CompileError, I2cProfile, Model, Port, PortDirection, PortType,
                             RecordError, Show, SpiProfile, encode_presence, record_fixed, record_number,
                             record_read_table, record_register, record_table, record_uint, record_unpack)
from nxs.personality.pins import HOST_ADDRESS
from nxs.personality.records_cam import CamFacts, DecodedControl, FamilyRecords
from nxs.records.fields import (ACTION_PARAM, ACTIONS, EXPOSURE_PARAM, FRAME_LENGTH_PARAM, FRAME_PERIOD_PARAM,
                                GAIN_PARAM, LINE_TIME_PARAM, MODE_PARAM, PART_PARAM, PARTS, TRIGGER_OFFSET_PARAM,
                                TRIGGER_PARAM,
                                control_register, decode_presence)

__all__ = [
    "ACTIONS",
    "ACTION_PARAM",
    "ADDRESS",
    "Addresses",
    "ApplyLaw",
    "CamFacts",
    "CamPersonality",
    "CameraLaws",
    "CompileError",
    "CompiledDriver",
    "DOOR",
    "DecodedControl",
    "ENCODINGS",
    "EXPOSURE_PARAM",
    "FLASHED",
    "FRAME_LAWS",
    "FRAME_LENGTH_PARAM",
    "FRAME_PERIOD_PARAM",
    "Facts",
    "FamilyRecords",
    "Frame",
    "GAIN_MDB",
    "GAIN_PARAM",
    "HEAD_DATA_TYPE",
    "HEAD_LANES",
    "HOST_ADDRESS",
    "I2cProfile",
    "LINE_TIME_PARAM",
    "LawFamily",
    "MODE_PARAM",
    "MipiContract",
    "Model",
    "NxsHubDevice",
    "OWNED",
    "OwnerBlock",
    "OwnerFacts",
    "OwnerPackage",
    "PARTS",
    "PART_PARAM",
    "POD",
    "PULSED",
    "Personality",
    "Port",
    "PortDirection",
    "PortType",
    "PortView",
    "RecordError",
    "RegSpec",
    "SEN",
    "STAGED",
    "STAND_IN",
    "SYNC_UP",
    "Served",
    "Show",
    "SpiProfile",
    "TRIGGER_OFFSET_PARAM",
    "TRIGGER_PARAM",
    "action_inputs",
    "apply_law",
    "cable_connector",
    "camera_options",
    "control_register",
    "converge_held",
    "decode_presence",
    "delivery",
    "encode_presence",
    "expect",
    "fills",
    "frames",
    "head_of",
    "held",
    "held_cameras",
    "install_hint",
    "listener",
    "node_build",
    "programs",
    "record_fixed",
    "record_number",
    "record_read_table",
    "record_register",
    "record_table",
    "record_uint",
    "record_unpack",
    "running_mode",
    "slots",
    "to_int",
    "w",
]


def held_cameras() -> Tuple[Served, ...]:
    """Every camera this host holds, as a connector's block serves it, in the order the camera family's
    discovery finds them: each extends the product's set where the store holds its facts."""
    from nxs.camera.personalities import facts_of, names, shipped

    return tuple(Served(facts, not shipped(facts)) for facts in map(facts_of, names()))


# The laws load their families through the package discovery, which imports nothing of the camera family.
laws.use_loader(discovery)


#: The names read from their modules on first use, each by its module: `nxs.camera.dsl` and the NXS Hub's
#: class import a module of this package, which runs this module first.
LAZY = {"camera_options": "personalities", "CamPersonality": "dsl", "NxsHubDevice": "nxs_hub_dsl"}


def __getattr__(name):
    """The name `name` of `LAZY`, read from its module. AttributeError for any other name."""
    module = LAZY.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    return getattr(importlib.import_module(f"{__name__}.{module}"), name)
