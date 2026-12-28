# nxs

Python SDK and command-line tool for NXS sensor co-processors. The library
covers personality authoring and integration. A click personality is a Python
class compiled to VM bytecode, and integration is `open_client()`, decoded sample
streams and parameter access.

The `nxs` CLI is built on the same public imports. It runs WireSolver, the NXS model. A rig is declared in one `suite.yaml`, and the
solver settles each connection from the laws and port capabilities of its blocks.
Its actions compose a declared rig, bring its camera ports up and down, describe
a node, run a node's programs and set its parameters. An NXS Pod's programs include
the personality upload, the sample view and the firmware update, over I2C,
serial or CAN.

```python
from nxs.personality.transports import open_client

client = open_client("i2c", bus="/dev/i2c-2", address=0x30)
for sample in client.iter_samples():
    handle(sample.values)
```

## Contracts and agents

To have an AI agent set up a robot, point it at [skills/nxs-set-up-robot/SKILL.md](skills/nxs-set-up-robot/SKILL.md) and say what the robot has.

Every YAML the tool reads ships with a JSON Schema under `nxs/schemas/`. Among them are the declaration, the click and cam personality facts files, each NXS Hub directory's `nxs-hub.yaml` and its carrier defaults. Editors enforce the schemas through the files' `yaml-language-server` modelines, and CI enforces them on the shipped personalities and NXS Hub directories. `nxs describe` validates the declaration against its schema before the laws run. The `nxs-hub.yaml`, facts, blob and carrier-default loaders parse strictly, so an unknown key or a malformed value is an error naming the file.

`describe` also emits its document as JSON (`nxs describe --json`, `nxs describe cam1 --json`, `nxs describe cam1/A --json`), each conforming to the shipped `surface` contract. Shape is the schema's job. The timing and feasibility laws stay in code and answer through `nxs describe`: a refusal is one fact line, then the lawful alternatives under it.

`nxs mcp` serves the same actions to an AI agent over the Model Context
Protocol (install the `mcp` extra). Hand-written YAML and `nxs generate`
write one declared config, and the same laws judge it. The MCP tools operate
the hardware, and a refused request carries its refusal. See the MCP Tool
Reference in the released documentation set.

## Install

Requires Python ≥ 3.10. The base install covers every transport, I2C, Cyphal/serial
and Cyphal/CAN, through the bundled library. The `cyphal` extra adds pyserial for
the serial port autodetect. The Cyphal DSDL ships vendored in the wheel for yakut
and yukon, so they need no repo checkout and no `public_regulated_data_types` clone.

**uv**, native with direct device access. It is the only option on macOS, where
Docker cannot reach USB:

```
uv tool install 'aliensense-nxs[cyphal]'      # omit [cyphal] for an I2C-only install
```

**pipx**, on a camera host such as a Jetson. `--system-site-packages` keeps
the system's GStreamer bindings visible to the camera viewer, and `--force` with
`--pip-args=--upgrade` replaces an installed release:

```
pipx install --force --system-site-packages --pip-args=--upgrade aliensense-nxs
```

The core wheel carries no node: each host package, NXS Hub directory and personality is a
node package of its own, `aliensense-nxs-<slug>`. The release's assets carry every
node wheel. One command installs them into the tool's own environment, with the
camera kernel package of a Jetson or a Modalix:

```
nxs install
```

Offline, the release's bundle for the host's OS release carries the wheel with its
dependencies, the kernel package and the assets. `nxs install --from <directory>`
installs from the unpacked bundle.

**Container**, for fleet, hermetic, or locked-down hosts. It ships no ROS. See
`Dockerfile`:

```
docker build --build-arg EXTRA='[cyphal]' -t nxs:cyphal .
docker run --rm --device /dev/ttyUSB0 nxs:cyphal --transport cyphal-serial \
    --port /dev/ttyUSB0 --format json
```

`nxs compose` installs the platform's udev bus aliases and the tab completion
at `/etc/bash_completion.d/nxs`, writing under `/etc` through sudo. zsh
sources the same file after `autoload -U compinit && compinit`.

## Deploy to a Jetson

Sections 1 and 3.2 of the Integration & Operation Manual on the documentation
site carry each step, the `i2c` group and NVIDIA's camera hotfix among them. On
the Jetson, install the tool and the release's nodes, then compose the host:

```
sudo apt update && sudo apt install -y pipx
pipx install --force --system-site-packages --pip-args=--upgrade aliensense-nxs
nxs install
nxs compose
```

`nxs install` installs every node of the release and the camera kernel package
for the Jetson Linux release. The first `nxs compose` installs the host's files
and the boot entry that starts the camera buses, then asks for a reboot. A rig
then copies its rig profile from `/opt/aliensense/profiles/` and composes again:

```
cp /opt/aliensense/profiles/<profile>.yaml /etc/aliensense/suite.yaml
nxs compose
```

`nxs compose` asks before it installs a node the declaration names that the host
lacks, and `--yes` answers for a script. Run it until it exits 0, rebooting each
time it prints `host: reboot needed` or `<port>: reboot needed`.

The target keeps exactly one nxs, the pipx install. Never copy the source tree
to the target and never `pip install -e` there: a second copy shadows the wheel
and personality edits stop reaching the compiler.

**Iterating on a personality** needs no redeploy. Compile on the dev host,
ship the image:

```
nxs personality check ./my_imu -o my_imu.nxs --param bus=spi    # dev host: compile only
scp my_imu.nxs <user>@<jetson>:
ssh <user>@<jetson> nxs <pod> run upload my_imu.nxs
```

An image whose format predates the installed tool is refused together
with its rebuild command.

Then bring the sensor up with the **Quick start** commands below
(`describe`, `run upload iam20680 --param sample_rate=250`,
`run view`).

## Quick start

```
nxs describe
nxs run upload iam20680 --param sample_rate=250
nxs run view
nxs run firmware zephyr.signed.bin
```

With no node named, `run` and `set` address the NXS Pod the transport flags
reach. A declared NXS Pod is named in front of the action
(`nxs nxs-pod-cam0-a run view`), and `nxs compose` saves its declared
personality in its store.

The default transport is I2C on a Linux host (Jetson/SBC) and
cyphal-serial on macOS or Windows, which have no `/dev/i2c-*`. `$NXS_TRANSPORT`
overrides the choice (`i2c`, `cyphal-serial` or `cyphal-can`). `$NXS_BUS`
sets the I²C bus and `$NXS_PORT` the serial port or SocketCAN interface,
or pass `-t`, `-b`, `-p` per command. `nxs --help` lists every command.

## ROS 2

`nxs ros2` maps the device-served field descriptors onto standard ROS 2
messages by semantic, with no per-sensor configuration. With a
declaration it bridges every NXS Pod: one on a camera link under
`nxs/<port>/<link>/...`, any other under its node's name without `nxs-`.
With `--pod` or explicit transport flags it bridges one device. Install the wheel with the
`ros2` extra (`aliensense-nxs[cyphal,ros2]`) into a sourced ROS 2 environment.
`rclpy` comes from the distribution, and only this command imports it. Then run:

```
nxs ros2 --plan     # print the topic plan, no ROS required
nxs ros2            # publish; ros2 topic echo nxs/<port>/<link>/imu
```

The topic table, timestamp and covariance conventions are in the
integration manual's ROS 2 section.

## Cameras

`nxs` brings up and drives camera chains, an image sensor behind a serializer behind a deserializer link. Two kinds of node describe the hardware, both found at run time. An **NXS Hub directory** carries the deserializer's and the serializer's facts, the hooks that compose a port and the carrier defaults. A **cam personality** carries one sensor's facts, its program and its register tables, and every link offers every installed one. The tool is hardware-agnostic, and the NXS Hub directory and the cam personality are the camera's self-description.

An action takes a port, or one link of it as `<port>/<link>`. `set` and `run`
take the node in front of the action:

```
nxs describe cam0                  # presence of every device on every link, then the readbacks
nxs describe cam0/A                # the modes, rates and parameters of the camera on link A
nxs up cam0                        # bring the port's links up (constructs as needed)
nxs cam0/A set exposure=4000us     # a parameter on one link, judged by the laws; a refused
                                   # value names the lawful alternatives
nxs host run view cam0             # a viewer window per camera link
nxs down cam0
```

`cam0` is the connector's stable name, since `nxs compose` installs the platform's udev aliases, and `cam0/A` and `cam0/B` are its links. The ports come from the declaration: which NXS Hub on which bus, which chains behind it, the declared mode and sync. A host without a declaration follows the booted device tree and the NXS Hub's carrier defaults, and `nxs generate --freeze` writes what it found.

Every host package, NXS Hub directory and personality is a node package of its own, `aliensense-nxs-<slug>`. The release assets carry them all as a wheelhouse, which `nxs install` installs beside the tool with no index read. `nxs install imx900` installs one node with the families it requires, and `nxs compose` asks before it installs a node the declaration names that the host lacks. `nxs install <directory>` installs a cam personality from its source.

A development host names its own cam personality trees with `$NXS_CAM_PERSONALITIES`. An NXS Hub is found by its node package's entry points. Without a node package for the declared deserializer, or a cam personality for the declared sensor, the tool says so. Authoring a cam personality is the Cam Personality Reference (`docs/nxs-cam-personalities.md` in a standalone checkout), shipped with the product documentation. The guide set on the documentation site (https://aliensense.github.io/nxs-docs/guides/) goes from a fresh Jetson or Modalix to a running rig.

## Reference

The full interface contract (register map, procedures, framing, limits)
is the NXS host interface specification, shipped with the product
documentation.

## Building from source

The Cyphal DSDL is vendored into the wheel but not committed. It is assembled
from the firmware's `dsdl/aliensense` types and the full `uavcan` namespace of
OpenCyphal's `public_regulated_data_types`. yakut and yukon need that namespace
beside the vendor types (`uavcan.node`, `uavcan.file` and their dependencies).

A standalone checkout carries the bundle in `nxs/dsdl/` already, assembled
by the release pipeline before building the wheel. Run that step by hand before building the cyphal
container or running the cyphal tests from a fresh source checkout:

```
../scripts/vendor-dsdl.sh        # needs `west update`, or PRDT=/path
```
