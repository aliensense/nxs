# NXS — Cam Personality Reference

Applies to: NXS SDK 1.4.x · `nxs` camera ports · `nxs-hub.yaml` API 1 · NXS image format 1.4

| Document set | |
|---|---|
| [NXS Device Interface](nxs-device-interface.md) | what a device serves at its doors, and how a host drives it |
| [Glossary](nxs-glossary.md) | one word for each thing |
| [Technical Specifications](nxs-specifications.md) | capability summary tables |
| [Device Reference](nxs-device-reference.md) | interfaces, performance and limits, shipped personalities, versioning |
| [Interface Description](nxs-host-interface.md) | transports, register map, commands, procedures |
| [Integration & Operation Manual](nxs-integration-manual.md) | design-in, host setup, workflows |
| [Click Personality Reference](nxs-click-personalities.md) | authoring personalities for unsupported sensors |
| **Cam Personality Reference** (this document) | describing camera chains for the camera ports |
| [MCP Tool Reference](nxs-mcp.md) | operating and configuring through an AI agent |

## 1. The authoring model

A camera chain is an image sensor behind a serializer behind a deserializer link, with an NXS Pod beside the sensor. Three programs share the chain and none of them knows a sensor by name. For a head behind an NXS Pod and for an NXS Camera, the overlay carries a node at the map's address, with the mode nodes.

The mainline kernel driver reads the door's header, region table, description and ranges there at probe and builds one control per row. The Jetson driver keeps the controls of its mode nodes and maps each to its row by id at every capture session. A bare head keeps the universal driver. That driver knows what the device tree tells it: the sensor's address, its register and value widths, the modes, the control table.

The node each camera channel gets follows the owner of the NXS Hub's bus, the node that feeds its `csi.i2c` or `mezz.i2c` port. On the owning host an NXS Pod's channel binds the map's driver, `aliensense,nxs-csi2`, at the camera door, one above the NXS Pod's alias. An NXS Camera's channel binds it at `0x31` on its connector, and at its link's camera alias behind an NXS Hub. A host that takes the stream of an NXS Hub that an NXS Module owns is a passive host. Its channels bind the same driver marked `aliensense,passive`, with the mode table the camera door would serve in `aliensense,modes`. That driver takes its formats with no I²C transfer, and the owner brings the chain up.

On a SiMa Modalix a bare head's channel binds that passive node too, at its link's alias with its personality's whole mode table. Every node there carries the whole table, a camera door's included, so a mode inside it changes no boot file.

The NXS Pod holds the **cam personality**: the sensor's program and the records it serves back. The NXS Pod runs the program on its bus when the host hands it the bus token or a commit lands on the camera door.

The `nxs` tool holds the compiler, the deserializer and serializer choreography, and the six actions. It also holds the overlay generator that turns the NXS Pod's records into the host's device tree. Every fact about a sensor comes from its personality. Those facts are the I²C address, the register and value widths, the alive check, the modes, the controls, the laws and the capture facts.

Two things are authored against this document. An **NXS Hub directory** describes an NXS Hub: its deserializer and serializer chips, the blocks that assemble a stream, and its carrier defaults. A **cam personality** describes an image sensor: `<name>.yaml`, the digitized datasheet, `<name>.py`, the behaviour the NXS Pod runs, and its register tables. The same compiler as for a click personality compiles it into an NXS image whose program runs as entries ([Interface Description §10.1](nxs-host-interface.md)).

A cam personality is a camera node's `type`, and no NXS Hub owns one. A declaration sets the camera node's `mode` and `fps` parameters and its `address` pin where it has one. On a connector it also sets the camera's `gain` and `exposure` parameters (§4, §6). Every port offers every installed cam personality, behind an NXS Hub or on the connector, and the laws refuse a pairing the port cannot run. What ships to a robot is the compiled image, uploaded into the NXS Pod's store.

Everything in this document uses an invented hardware family (vendor `acme`). No value in any example is a real device's.

### 1.1 Relation to Linux conventions

A cam personality's facts file and a Linux devicetree binding do the same job in the same schema language. Each states what a node of one `compatible` may carry, and each is json-schema. A binding is in the kernel's YAML subset ([devicetree binding schemas](https://docs.kernel.org/devicetree/bindings/writing-schema.html)), a facts file under `nxs/schemas/cam-personality.schema.json`. Where a key of the facts file states a fact the kernel already names, the two map as follows:

| Facts file | Linux |
|---|---|
| `meta.compatible` | the node's `compatible` |
| a mode's `geometry.lanes`, and the host's `<connector>_lanes` parameter | the count of an endpoint's `data-lanes` ([video-interfaces.yaml](https://www.kernel.org/doc/Documentation/devicetree/bindings/media/video-interfaces.yaml)) |
| `capture.clock_noncontinuous` | the endpoint's `clock-noncontinuous`, same file |
| the frame law: line length and frame length against the clock | the frame interval from the blanking controls and the pixel rate ([camera sensor drivers](https://docs.kernel.org/userspace-api/media/drivers/camera-sensor.html)) |

A binding constrains one node. The tool also judges feasibility across nodes, such as a pair on one line or the lanes against the NXS Hub's output. It answers a refusal with the lawful alternatives. The kernel still gets a standard description: the tool generates the devicetree overlay for the capture stack from the same facts (§3.1).

## 2. NXS Hub and cam personality directories

`nxs` reads NXS Hubs and cam personalities apart, since an NXS Hub and a camera head are separate nodes of the rig. An NXS Hub is a node package, and the cam personalities have a search path of their own (§2.2). An NXS Hub's blocks reach the cam personality of a link's camera node through the camera connected to the link.

### 2.1 An NXS Hub directory

An NXS Hub directory is a Python package, and a release ships it as a node package. The node package names one entry point in the group `nxs.nodes` for each node type the NXS Hub brings. Each entry point names that type's block (§5). The shipped NXS Hub names two:

```
maxim,max96792a = aliensense_nxs_max96792a.pixelmate.deserializer:Deserializer
maxim,max96793 = aliensense_nxs_max96792a.pixelmate.source:Source
```

`nxs` finds an NXS Hub by these entry points alone and searches no directory. A declaration that names a type no installed package serves is refused at its load:

```
suite.yaml.nodes.nxs-hub-cam0.type: 'acme,des1' names no host package, NXS Hub, NXS Pod, NXS Module or personality installed here
```

A connector with no NXS Hub node in its chain takes one camera node straight into the host's port. The camera family's lone head states that port's laws, and no NXS Hub is read.

```
acmerig/
  __init__.py          # the package
  nxs-hub.yaml         # the NXS Hub directory's index
  carrier.yaml         # the carrier defaults: the carrier's ports and links
  deserializer.py      # the NXS Hub node's block
  source.py            # each link source's block
  laws.py  probe.py    # the port laws and the scan-time bus operations the blocks publish
  des1/  ser1/         # deserializer / serializer: <chip>.yaml + <chip>.py (laws, program)
```

`nxs-hub.yaml` declares the contents, and its schema, `nxs/schemas/nxs-hub.schema.json`, rejects unknown keys:

```yaml
nxs_hub: acmerig
nxs: "1.4"                    # the release this directory is built for
product: Acme Hub             # the name the tool prints for the deserializers hooks_for names
chips: [des1, ser1]           # the NXS Hub's own chip directories
hooks_for: ["acme,des1"]      # the deserializer compatibles this NXS Hub is
carrier: carrier.yaml         # fallback port set; the declaration wins
# golden:                     # optional byte-exact reference sequences
#   hook: dual                # the bring-up the references prove
#   files: [golden/dual-base.yaml, golden/dual-addon.yaml]
```

The package's modules import the public `nxs` and `nxs.camera` modules and their own siblings. An NXS Hub directory never imports another. A block reads a camera's laws through the camera connected to its link, `PortView.camera_laws` (§4), and imports no law family. A chip's program class reads its facts file beside its module.

The NXS Hub directory a release ships is a node package of its own, `aliensense-nxs-<slug>` after its deserializer's model. The package carries the directory with comments stripped, under its `LICENSE-nxs-hub`, and no cam personality. The release compiles each of its chips that has a program class into a sealed image the package carries. The host runs those images through `libnxs` when it brings a port up.

The deserializer's program class declares the NXS Hub's ports as its `PORTS`, which the image carries as its `PORTS` record ([Interface Description §10.1](nxs-host-interface.md)). They are the two links in and two connectors, each a cable with the lines it carries as its members:

```python
PORTS = (Port("gmsl.A", PortType.GMSL, PortDirection.INPUT),
         Port("gmsl.B", PortType.GMSL, PortDirection.INPUT),
         Port("host", PortType.CONNECTOR, PortDirection.BUS),
         Port("csi.csi", PortType.CSI, PortDirection.OUTPUT),
         Port("csi.i2c", PortType.I2C, PortDirection.INPUT),
         Port("csi.reset", PortType.GPIO, PortDirection.INPUT),
         Port("module", PortType.CONNECTOR, PortDirection.BUS),
         Port("mezz.csi", PortType.CSI, PortDirection.OUTPUT),
         Port("mezz.i2c", PortType.I2C, PortDirection.INPUT))
```

Each member and each link takes a physical connection, since its type carries bytes in hardware. A port of type `value` is a value port, whose value the executor copies ([Interface Description §10.1](nxs-host-interface.md)). They are the ports of an NXS Hub node in the declaration, and `nxs describe acme,des1` prints them with the node's parameters. A link takes a serializer's or a GMSL camera's `gmsl`. The `host` connector plugs into the host's camera connector, and `module` into an NXS Module's `mezz` connector. The one source of `csi.i2c` or `mezz.i2c` owns the NXS Hub's bus (§6).

The program's parameters are the run parameters its schedules stage, and the image's `PARAMS` record holds none of them. A parameter declared with `public=True` has a row in the record, with its `PRESENTATION` entry beside it, which the graph sets by name.

The program declares the parameters a declaration sets on the NXS Hub with `declare_parameter`, beside the run parameters its entries stage. Each takes the values, standard id, `show` and `labels` of the [Click Personality Reference §4.3](nxs-click-personalities.md), and a kind of run or apply. No entry reads it and no config overrides it: the graph's schedule stages it into the run parameters. Their rows ride the image's `PARAMS` record with how each reads, and `nxs describe acme,des1` prints them with the values each admits.

The shipped NXS Hub declares these parameters:

| Parameter | Values | Default | What it sets |
|---|---|---|---|
| `sync_source` | `free`, `fsync`, `external` | `free` | Each camera at its own rate, the NXS Hub's pulse at one rate for the pair, or the pulse on its trigger pin |
| `sync_fps` | 1 to 240 fps, served in mfps | 30 | The frame-sync generator's rate, declared under `fsync` alone |
| `gain` | 0 to 72 dB, served in mdB | 0 | The one gain the `up` schedule commits on every camera behind the NXS Hub, where the declaration states it |
| `exposure` | 0 to 1000000 us | 0 | The exposure that locks every camera in free run beside a declared gain. 0 locks none, so free run refuses a gain beside it |
| `link_a_power`, `link_b_power` | `off`, `on` | `on` | The supply of the head on link A or link B |
| `csi_lanes` | 1, 2, 4 | 4 | The lanes of `csi.csi`. Unpinned, it takes the most lanes the host connector it feeds also takes |
| `csi_rate` | 100 to 2400 Mbps | 2400 | The lane rate of `csi.csi`. Unpinned, it takes the lower of its ceiling and the connector's, on any number of lanes |
| `mezz_lanes` | 2, 4 | 2 | The lanes of `mezz.csi` |
| `mezz_rate` | 100 to 2400 Mbps | 2400 | The lane rate of `mezz.csi` |
| `mezz_streams` | `auto`, `A`, `B`, `both` | `auto` | The camera links `mezz.csi` carries. `auto` carries every camera link |
| `mezz_copy` | `off`, `on` | `off` | `on` makes `mezz.csi` a copy of `csi.csi`'s output, at its lanes, streams and lane rate |
| `link_a_address`, `link_b_address` | 0x44, 0x46 | 0x44, 0x46 | The address the source of link A or link B takes, which its `address` parameter takes through the connection |
| `gmsl_a_rate`, `gmsl_b_rate` | 12 Gbps | 12 | The rate of link A or link B, which the source's `gmsl_rate` matches |
| `csi_clock`, `mezz_clock` | `continuous` | `continuous` | The clock lane of `csi.csi` or `mezz.csi`, the facts' `outputs.<port>.clock_mode` |
| `csi_embedded`, `mezz_embedded` | 2 | 2 | The channel the output's maps park each stream's embedded-data line on, which no stream rides |
| `csi_pclk`, `mezz_pclk` | 12000 MHz, served in kHz | 12000 | The output's nominal pixel clock, the facts' `outputs.<port>.pclk_khz`. A receiver times its lanes from the lane rate and reads no pixel clock |

The last three rows are attributes the facts fix, each with one value. The NXS Hub's block states them beside the image's rows in its description (`with_port_rows`), since no schedule stages them.

The NXS Hub's block narrows these parameters through its `options(view)` (§5.5). Under `fsync` the trigger pulse sets the exposure, so `exposure` is not declared. `sync_fps` then takes the whole rates the trigger laws admit for the port's cameras at their modes, and in free run it is not declared. The solver settles each CSI output's lanes, lane rate, clock mode, embedded-data channel and pixel clock across the physical connection to the port it feeds.

The solver settles each attribute that both ports of a connection state. A value the declaration pins on one end stands where the other end takes it. An unpinned attribute takes the largest value both ends take: the most lanes, the lower rate ceiling. A pinned value the other end does not take is refused with the arithmetic, as `rate: nxs-hub-cam0.csi_rate 2400 into host.cam0_rate, whose ceiling is 1200 Mbps`. The lane law then judges the declared modes at the solved lanes and rate (§3.1).

A port type names its limit attributes: the lanes and the lane rate of a `csi` port, the rate of a `gmsl` port. A source that states one feeds no input whose block states no parameter for it. `nxs compose` refuses the connection and names `nxs describe <type>`.

The NXS Hub's block stages these parameters into the run parameters. `link_a_power` and `link_b_power` become `supplies`, link A in bit 0 and link B in bit 1. `csi_lanes` becomes `csi_a`, `mezz_lanes` and `mezz_copy` become `csi_b` and `copy`, and `sync_fps` becomes the generator's `fsync_period`. `csi_rate` and `mezz_rate` become `lane_rates`, each output's rate register value in a byte of it, port A's the low one. `sync_source`, `gain` and `exposure` reach the camera blocks' staging and the programs, and a declared frame sync or gain runs at the bring-up. The bring-up's first entry powers the heads `supplies` keeps on, and the recovery's dip restores the same supplies.

`mezz_streams` gives `streams` the pipes of the links it names on port B, and a named link with no camera is refused. A copy carries port A's streams. So the laws refuse a `mezz_streams` beside `mezz_copy: on` that names fewer links: `port B copies port A's PHY, so it carries port A's streams (link A, B), not link B`.

A copy also runs port A's lane rate, since port B's own PLL clocks it at `mezz_rate`. A copy at another rate underflows on the receiver. So `nxs compose` refuses a `mezz_copy: on` whose `mezz_rate` is not `csi_rate`, with both rates in the line: `port B copies port A's PHY, so it runs port A's 1200 Mbps a lane, not 2400`. An unpinned rate is the one the connection settles, else 2400.

Port A runs its own `csi_lanes` whichever output the owner takes, and `csi_a` stages them. An NXS Module that owns the NXS Hub through `mezz.csi` therefore leaves port A at `csi_lanes`, 4 where unpinned. A copy runs port A's lanes. So `nxs compose` refuses a `mezz_copy: on` beside a `csi_lanes` other than `mezz_lanes`, with both counts in the line: `port B copies port A's PHY, so it runs port A's 4 lanes, not 2`.

The carrier's port expander takes the NXS Hub image's raw writes through the NXS Hub's window. Each link's serializer is a block with its own image (§2.1.1), and the NXS Hub image writes none of its registers.

The NXS Hub image runs one entry per run. `entry` is a range parameter from 0 to 21:

- 0 and 1: the port's setup, which starts the generator at `fsync_period` ticks and ends with link A's control channel alone, then both channels open. The setup turns port A's initial and periodic deskew off at 1.5 Gbps a lane or less
- 2 to 7: one link's entries, the link `link` names, 0 for A and 1 for B. The link is put to listen at the serializer's strap defaults, and its one-shot locks it. The link goes to 12 Gbps after its serializer's link program. Its pipe stops, its pipe runs, and its video lock is read.
- 8: port B's routing
- 9: the NXS Hub's `status` role, its `status` program every tick. It reads each link's lock and its pipe's video lock, the NXS Hub's answer, port A's PLL lock and the generator's rate
- 10 to 12: the generator at `fsync_period` ticks, the generator off and the park
- 13 and 14: the gate of `output` opened and closed
- 15 to 17: the heads' supplies as `supplies` masks them, the recovery's dip of the same supplies, and the NXS Hub's reset
- 18: the link's retrain once its head streams, the link `link` names. Its pipe goes back to its own stream, its one-shot resets the link's data path, and its lock is the gate.
- 19: the `lost` entry of the link `link` names, the step of the NXS Hub's `recover` program for a link that went down. It counts the run in the link's field of `counts`, and the link is put to listen. On a pair of one kind, `pair_same` 1, whose NXS Hub runs both channels and whose other link's lock reads set, the stand-in follows. The host package decides `pair_same`: a host whose capture session ends once its frames stop takes the stand-in, and any other host leaves it 0. A port that came up with one link runs it in single-link mode, and its absent link takes no stand-in. The link's pipe takes the other link's stream, and entry 18 points it back.
- 20: the `single` entry, the `up` schedule's step after the links' remaps and before their parts. With one link locked and the other not, it runs the locked link alone in single-link mode. CTRL0 takes the link's channel with its one-shot, and the link's lock is the gate. It writes no deskew. With both links locked or neither it writes nothing
- 21: the NXS Hub's `counts` role, its `counts` program after `status`, at the owner's cadence. It reads BACKTOP11 and counts a line-memory overflow, and reads each link's decode error counter, CNT0 and CNT1. Each read clears what it read

The rig's facts arrive as the other parameters: `csi_a`, `lane_rates`, `dt`, `csi_b`, `streams` and `copy`. The setup writes port A's rate from `lane_rates` with its PLL held in reset, and the `outputs` entry writes port B's. `head_rename` packs the renames the setup writes toward the links, each NXS Pod driven head's address to 0x7E, an address no device answers.

The NXS Hub's staging sets `pair_same` 1 on a pair of one sensor kind in one mode at one address. It does so only for a host whose capture session needs the stand-in, and any other port keeps 0. The `status` entry returns its bits in `result` and ends without a fault, so the programs that watch them decide what follows. It reads each link's `fed` bit from the NXS Hub's routing, whichever program set it. The `lost` entry writes no result. The image declares 16 parameters.

The executor stages a status run's `result`, `counts` and `fsync_rate` from the NXS Hub's slice of the port Context, and a `recover` run's alike. The `status` entry reads the line-memory overflow probe once, which clears the latch. It adds one to the overflow count in `counts` when the probe reads set. So the count runs on across reads, whichever program ran the read. It reads the generator's period and stores the rate, 0 while `FSYNC_0` reads the generator off. The overflow count in `counts` wraps at its width, and each link's recoveries stop at 255.

The deserializer's program class names its output values in `VALUES`, each a name, the parameter, the first bit and the width. The image of a program that offers ports carries them as its `VALUES` record. A link's resource names its `locked` value as the resource's readiness ([Interface Description §10.1](nxs-host-interface.md)):

| Value | Parameter and bits | Written by |
|---|---|---|
| `gmsl.A.locked`, `gmsl.B.locked` | `result` 0, 1 | the `status` entry, from each link's lock bit |
| `gmsl.A.video`, `gmsl.B.video` | `result` 2, 3 | the `status` entry, from pipe Y's and pipe Z's video lock |
| `gmsl.A.fed`, `gmsl.B.fed` | `result` 4, 5 | the `status` entry, set while the link's pipe takes the other link's stream and that link locks |
| `alive` | `result` 6 | the `status` entry, set when the NXS Hub answers its own address |
| `csi.pll` | `result` 7 | the `status` entry, from BACKTOP1's CSIPLLY_LOCK, port A's transmit PLL |
| `csi.overflow` | `counts` 0 to 15 | the `counts` entry, one more for each read that finds BACKTOP11's LMO_Y or LMO_Z set |
| `fsync.rate` | `fsync_rate` 0 to 31 | the `status` entry, the generator's rate in hundredths of a hertz, 25 MHz over its period |
| `A.recoveries`, `B.recoveries` | `counts` 16 to 23, 24 to 31 | the `lost` entry, one more for each run of the link's `recover` program |
| `A.errors`, `B.errors` | `result` 8 to 15, 16 to 23 | the `counts` entry, one more for each read that finds the link's raw decode error counter set. The read clears the counter. The link's forward error correction fixes these, and the NXS Hub's table shows the bit errors it fixed and the blocks it could not fix |

A link's entry writes that link's bits on the NXS Hub alone, so the other link's stream is never touched. The schedule names the link's resource on each such step. The executor skips the steps of a resource that is down and runs a joining link's steps alone, while the other link streams ([Interface Description §6.15](nxs-host-interface.md)). A wait that runs out in a link's entry faults at the register it waited on, and the executor takes that link's resource down.

The deserializer's program class names its entries in `ENTRIES`. Each name, 15 characters at most, maps to the value of its `entry` parameter that selects the entry. The image of a program that offers ports carries them as its `ENTRIES` record ([Interface Description §10.1](nxs-host-interface.md)). The solver compiles a graph image only against a program that names its entries, so every schedule names entries the program runs.

The port's bring-up is its owner's program `up`. The NXS Hub's block fills the port's setup, each link's join steps, the gate, the declared frame sync and the declared gain into it. The owner's own steps after them count the frames. Every other schedule the block fills is one of its programs, by the schedule's name, in the graph image's `GRAPH_PROGRAMS` record:

| Program | Runs | What it does |
|---|---|---|
| `reset` | on the ask, or due for the owner's port look when a link falls twice inside 60000 ms | the supplies' dip and the NXS Hub's reset, then the port's bring-up |
| `status` | every tick | the `status` entry into the NXS Hub's slice |
| `sync`, `free` | on the ask. The program `up` runs the steps of `sync` under `fsync` and `external` | the generator and each head's trigger conversion, or the return to free run |
| `gain` | on the ask, where the declaration states a gain. The program `up` runs its steps | the gain and the exposure on each camera door |
| `park` | at the park | the generator off, the outputs parked and each head in standby |
| `gate-on`, `gate-off`, `timing` | on the ask | the gate of the output that feeds the owner, and each head's timing at the port's line |
| `join` | when the link's readiness rises, once past 5000 ms, and on the ask, one link's steps at a time | a link's join into a running port |
| `head-reset` | on the ask, one link's steps at a time | the source's `reset` of the link's head alone: its reset line pulsed, its wake waited |
| `recover` | when the link's readiness falls, once at each fall and once more after 60000 ms down | the link's `lost` entry, one program per link, holding its link alone |
| `relisten` | every 15000 ms while the link's readiness stays down, with no limit | the link's `listen` and its `remap`, the remap soft: the strap rate, then 12 Gbps where the link does not lock, holding its link alone |

The setup starts the generator on every port. On a port with no `sync` program, the `up` program turns it off after the setup. A bring-up in free run therefore leaves `FSYNC_0` at 0x0E, as the `free` program does. A set of the sync and its way back return the NXS Hub to the registers the bring-up left.

The gate schedules gate the output that feeds the port's owner. That is `csi.csi` for a host's connector. An NXS Module that owns the port gates the output its `mezz.csi` takes, `mezz.csi`. A replica on `mezz.csi`, `mezz_copy: on`, takes `csi.csi`'s gate.

#### 2.1.1 The serializer

The serializer is the block that feeds a link. Its directory beside the deserializer's holds its facts and its program class, `Max96793(NxsHubDevice)` in `max96793/max96793.py`. The release seals its image as `max96793.nxs` beside the NXS Hub's, in the NXS Hub's node package. A declaration names one serializer node per link, `ser-cam0-a: {type: "maxim,max96793"}`, between the NXS Pod or the head and the link.

Its ports are the connector `csi`, which an NXS Pod's `ser` connector or a head's `csi` connector joins, and `gmsl`, a gmsl output. The connector carries `csi.csi`, a csi input, `csi.i2c`, an i2c output, and `csi.trigger`, a gpio output. Its parameters:

| Parameter | Values | Default | What it sets |
|---|---|---|---|
| `address` | 0x08 to 0x77 | 0x42 | The address the graph gives it: the NXS Hub's `link_a_address` or `link_b_address` through the connection. A declared value that differs is refused |
| `gmsl_rate` | 12 Gbps | 12 | The link's rate, an attribute of `gmsl` the NXS Hub's `gmsl_a_rate` or `gmsl_b_rate` matches |
| `csi_lanes` | 2, 4 | 4 | The lanes of the head that feeds it. A declared value that the head's mode does not drive is refused |
| `csi_data_type` | `RAW10`, `RAW12` | `RAW10` | The data type of that head's stream, held the same way |

Its image runs one entry per run, each a step of its block in a link's schedule. The owner runs it through the NXS Hub's control channel:

- 0 `address`: at the strap address, 0x42, DEV_ADDR takes `addr`. A serializer its link program left at its own address answers nowhere there, so the step is soft
- 1 `gmsl`: the link program, 12 Gbps GMSL3 with FEC, and its own one-shot, which drops the link until the NXS Hub's `program` follows
- 2 `release`: the control setup, the non-continuous clock and MFP0 local-high, which releases the head
- 3 `translate`: the host's translations from `map`, each translation's alias and target
- 4 `reset`: the head's reset. MFP0 is driven low for 20 ms, then local-high. The entry then waits 20 ms more and `wake` ticks of 10 ms
- 5 `csi`: the CSI block for `lanes` and `dt`, the lane count again, then MFP5 subscribed to the NXS Hub's frame-sync GPIO
- 6 `status`: the serializer's `status` role, which the graph runs as its `counts` program at the owner's cadence. Each register its latched error rows read is read once, which clears it: `TUN_STATUS`, `VIDEO_TX2`, `CSI_ERR_L`, `CSI_ERR_H`, `MIPI_ERR_A` and `MIPI_ERR_B`. One is added to `errors` for each whose latched bits read set, and the register's bit is set in `latched`

Its program names its output values as its `VALUES` record. `errors` is bits 0 to 15 of the `errors` parameter. Then one bit per latched register follows, `err.TUN_STATUS` to `err.MIPI_ERR_B`, bits 0 to 5 of `latched` in the order above. The executor stages `errors` from the serializer's slice of the port Context, so the count runs on across reads. `latched` starts each read clear, so its bits name the registers that read found set. The delivery check runs one status pass after its count and names each link whose count moved.

MFP0 is the head's reset line. It drives a bare head's reset, and an NXS Pod copies it onto its head's reset once a main-loop cycle of about 8 ms. The 20 ms at each level outlast two such cycles, so a head behind an NXS Pod takes the pulse as a bare head does. A link's `up` and `join` run `reset` right before the head's configure, so the configure of each starts from the head's reset state. The NXS Hub's `head-reset` program runs it alone on one link. An NXS Camera programs its own sensor and takes no reset.

Each run stages its parameters from the graph image (Interface Description §10.1). Its `GRAPH_BLOCKS` row's base staging holds them, each by the parameter the program names. `addr` is the address the graph gives it, and `map` the link's translations, 7 bits each. `lanes` and `dt` are the lanes and the data type of the link's head. Its `status` entry is its program that runs on every tick. A serializer of another part offers the same roles under the same parameter names, and a GMSL camera offers the roles its program needs.

`wake` is the head's wait after its reset release in 10 ms ticks, 1 to 10. It comes from the head's facts, `program.wake_ms`, read through the camera connected to the link (§3.1). A head whose facts state none takes 40 ms, and one past 100 ms is refused.

### 2.2 A cam personality directory

A cam personality is one directory, named for the sensor:

```
cam1/
  cam1.yaml            # the datasheet: registers, modes, laws, capture facts
  cam1.py              # the behaviour the NXS Pod runs: probe(), configure()
  cam1_init.yaml       # register tables the behaviour loads
  cam1_mode_full.yaml
  blobs/               # captured programs the modes name, if any
```

The directory and its two main files carry the name of the class in `<name>.py`, in small letters: `cam1` for `Cam1`. The name takes no underscore. The upload compares the directory's name with the class's and ignores case alone, so `my_cam` for `MyCam` is refused. The link stays down then, and `nxs describe <port>` reads `the owner's store answered my_cam with another image than build <crc>`. `nxs personality check` does not find it.

`nxs` reads cam personalities in order, the most specific first. The paths in `$NXS_CAM_PERSONALITIES` come first, colon-separated, and every path must exist. Then come the personality store, `/opt/aliensense/personalities/<name>/`, each installed node package, and a source checkout's own `cam_personalities/`. The checkout's own is read only where `$NXS_CAM_PERSONALITIES` names no path. The sealed images in the store and the node packages come last, read from their trailers. A name resolves on the first path that carries it.

A compatible, a camera node's `type`, resolves on the first path whose personality names it, else on the first sealed image that names it. It reaches that personality whatever its name, also where an earlier path holds that name for another sensor. A personality installed into the store therefore takes the place of a shipped one of its compatible. Each name and each compatible resolves once, whatever was looked up before. A store directory that takes a shipped personality's name for another sensor is named once on standard error, where a command first reads them. `nxs install` refuses to create one.

`nxs install ./cam1` checks the directory and copies it, its tables included, into the store as `/opt/aliensense/personalities/cam1/`. The store holds one personality of a compatible, so the install refuses a second one under another name and names both. A click personality lands there in the same shape ([Click Personality Reference §5](nxs-click-personalities.md)). Every port offers every installed cam personality, on an NXS Hub's links and on the connector. A sensor that nothing installed describes is refused by name:

```
no installed cam personality describes 'acme,cam9' (installed: cam1, cam2; searched: <paths>); install one: nxs install cam9, or nxs install <directory> (a personality of your own, which the nxs-generate-personality skill writes from the sensor's datasheet)
```

The release compiles every cam personality with a behaviour class into a sealed image. Its node package, `aliensense-nxs-<name>`, carries the image, versioned with the wheel. It requires the wheel of the law family it binds, `aliensense-nxs-sony-imx` for the IMX900 and the IMX335. The image's trailer carries the facts, and an NXS Pod serves its personality's records back. A host that never saw a sensor's source therefore still checks a declaration, lists modes, and generates the device tree for it.

The `nxs-generate-personality` skill shipped with the SDK writes a cam personality from a datasheet and a vendor setting file. The cam personality is authored against this document either way.

The skill wrote an IMX335 cam personality from the FRAMOS driver with no shipped personality in reach. It writes the sensor as the shipped one does in the start, the timing and the apply. Its configure takes the 10-bit A/D word of the driver's table, where the shipped table writes the word of a captured chain. It ends without the shipped table's gain, shutter and frame defaults, which the apply writes after it. It parks with the driver's master stop before the standby, and it offers the driver's three two-lane modes where the shipped one offers one.

## 3. Facts files

A chip's facts file, `<chip>.yaml`, is its digitized datasheet. The core keys are shown. `modes` applies to sensors, and `windows`, `outputs` and `pipes` to deserializers. The schema, `nxs/schemas/cam-personality.schema.json`, named by the modeline, also names the sections an NXS Hub directory's own modules consume (sync roles, test patterns, a mode catalog). The loader refuses a key it does not name.

```yaml
meta:
  compatible: acme,cam1       # the socket key: the carrier defaults' links match on this
  role: SEN                   # SEN / SER / DES
  i2c_addr: 0x36
  chip: generic               # the law family (sensors): its directory beside the cam personalities
  reg_bits: 16                # register address width
  val_bits: 16                # value width per register
  provenance: ACME CAM1 datasheet r1.2

registers:                    # named registers: addr, width, order
  CTRL:  {addr: 0x1000, width: 1}
  TRIG:  {addr: 0x1004, width: 1}
  SPEED: {addr: 0x1010, width: 2, order: le}

modes:                        # sensor operating points, by name
  mode_full:
    geometry: {width: 1920, height: 1080, bit_depth: 10, lanes: 2, rate_mbps: 800}
    timing:   {speed: 500}
    mipi:     {data_type: RAW10, embedded_lines: 0}
    table:    cam1_mode_full.yaml   # the delta table the NXS Pod program writes for this mode

limits:                       # numeric laws the family enforces
  speed_max: 1000
limits_source: {speed_max: datasheet}

status:                       # declarative health probes for describe
  - {name: running, reg: CTRL, decode: {0x00: "no", 0x01: "yes"}, desc: "run state"}
  - {name: speed,   reg: SPEED, format: int, desc: "line rate"}

runtime_forbidden: []         # registers no runtime step may ever write
```

`mipi.embedded_lines` and the capture rows' `embedded_lines` count the embedded-data lines the sensor emits with each frame. A stream's channel carries them unless the connection's source parks them on another channel, as the NXS Hub's `csi_embedded` names one. The overlay declares them where the channel carries them. The capture stack faults every frame that carries a line it did not expect.

A deserializer adds its link-window map, the register values that direct control traffic at one link, both links, or broadcast:

```yaml
windows: {A: 0x11, B: 0x12, broadcast: 0x13}
runtime_forbidden: [0x0FFF]   # e.g. a soft-reset register: bring-up only
```

A deserializer with two CSI outputs declares each output as one controller's port, and each video pipe with the register block that holds its maps. An output names its block, its controller, its code in a map's destination field and its reset bit. It also names its rate register, its PLL and its controller's registers. It may state its clock lane's mode, `clock_mode`, continuous when absent, and its nominal pixel clock, `pclk_khz`, which no receiver reads. A pipe names its arm and video-lock registers and its maps' registers. The NXS Hub's hooks send each pipe's maps to an output from these facts, and its status probes read each output back:

```yaml
outputs:                      # one controller's port each
  A: {block: 0x0440, controller: 1, dphy: 0b01, reset_bit: 1, clock: RATE_A, pll: PLL_A,
      deskew: TX_DESKEW_1, lanes: TX_LANES_1, alt_mem_map: TX_UNPACK_1, tunnel: TX_TUNNEL_1,
      clock_mode: continuous, pclk_khz: 12000000}
pipes:                        # the block that holds a pipe's maps
  Y: {arm: RX_ARM_Y, vlock: RX_LOCK_Y, block: 0x0440, map_en: TX_MAP_EN_1, maps: TX_MAP_1,
      dest_0_3: TX_DEST_1, dest_4_7: TX_DEST_HI_1}
```

**Status probes** power two readers from one declaration. `nxs describe cam0` renders every probe per chip, and the diagnostics read them across the chain. `expect:` marks a probe pass/fail, `mask:` selects bits, `decode:` maps values to words, `format: int` prints the number. The NXS Pod carries them as the STATUS record (§4, record type 10): name, register, format, mask, expected value and decode table. The `desc` text stays in the facts file, so a probe the NXS Pod serves prints its name alone.

A link's lock gates the schedules. `nxs describe <port>` reads it after one status pass, as the NXS Hub's `gmsl.<link>.locked` value, which the link's resource names as its readiness. It reads nothing through the window of a link whose value reads clear. An NXS Hub whose status role does not answer reads absent, and no link is read. The diagnosis and `generate` read the NXS Hub probe named `link_lock_<link>` with a `mask:` the same way. A probe the NXS Hub does not answer leaves its link unread as `link lock not read`.

**Modes** name the program that selects them. A mode with a `table:` is offered by the personality. Its value in the `mode` parameter is its index among the offered modes, in file order. A mode flagged `host_only: true` is offered by no program, so the camera's `mode` parameter does not name it and no declaration can. The laws still judge it, and `nxs <camera node> set mode=X` refuses it with `mode 'X': the NXS Pod program does not offer it; the laws still judge it`, naming the modes the program offers.

The pick for a camera node without a `mode` takes one mode per geometry, the first declared. A second depth runs when the declaration names it, `allpixel_2064x1552_raw10`, or a run sets it, `nxs <camera node> set mode=2064x1552-raw10`.

**The datasheet frame.** A `sony_imx` mode carries its row of the datasheet's register lists under `sony:`. The row holds the recommended frame length V_TR (`vmax`), at which the datasheet guarantees the imaging characteristics. It also holds the line length (`hmax`), the rate at them and the section that states them. The loader refuses a row without `vmax`, `hmax` or `section`.

The frame laws read V_TR from the row. A mode without one computes it from `timing`: a declared `min_frame_length`, else the rows plus the family's blanking formula. The row stays in the source. The MODES record carries the mode's timing facts, and a host that reads the NXS Pod computes V_TR from them.

```yaml
modes:
  mode_roi:
    geometry: {width: 1600, height: 1200, bit_depth: 10, lanes: 4, rate_mbps: 1500}
    timing: {hmax: 400}
    sony: {vmax: 1250, hmax: 400, max_fps: 148.5, section: "7.3.2"}
```

**`runtime_forbidden`** is the safety rail: registers that may appear in bring-up tables but that no composed runtime sequence may touch. The solver scans every composed stream against it and refuses on a hit.

### 3.1 Cam personalities

A sensor's directory is a **personality source**: the yaml above, the behaviour module (§4), and its register tables. Four sections make a sensor a full citizen of the stack.

**Identity.** A sensor with an identity register declares it. The tool detects the part through the link window, records it, and refuses a declaration the silicon contradicts. A sensor without one is declared only. Behind an NXS Hub the tool reads no identity of an NXS Pod's head, and the head's map says what it runs. A deserializer's facts file must declare its identity register, because the identity read is the gate every write stands behind. `nxs up` therefore refuses to program an NXS Hub it cannot verify, and `nxs generate --dry-run` names what answered.

```yaml
meta:
  device_id_reg: 0x0000       # MSB first
  device_id: 0x1616
  device_id_width: 2          # bytes (1 when absent)
```

Bare `nxs describe` finds a deserializer where its `i2c_addr` reads an id at `device_id_reg`, and a sensor by an acknowledge at its `i2c_addr`.

**The part.** A sensor that comes in a colour and a monochrome part declares the part its facts describe, `meta.chromacity`, `color` or `mono`. Colour is the default. One personality serves both parts where their register lists agree. The register that names the part on the head carries the part probe, `part`. It names the register, an optional `mask` and a `decode` from each code to its part.

A head that names its part only out of standby declares `wake`. The wake register takes `during` before the read and `after` once it is done, each write followed by `settle_ms`. The compiler closes the CAMERA_MAP record on the probe ([Interface Description §10.1](nxs-host-interface.md)). The NXS Pod runs it at boot and in the personality's first configure. It serves the part in the `LIVE` cell of the personality's read-only `PART` row at both doors ([Interface Description §6.11](nxs-host-interface.md)).

A program whose settings differ between the parts declares the run parameter `part`, values `1` colour and `2` monochrome, the facts' part its default. The NXS Pod stages the part its read named into it before the configure program runs, so one image serves both parts. A part that reads unknown leaves the default. A `part` parameter with another value, or one beside facts that declare no probe, is refused at compile.

```yaml
meta:
  chromacity: color            # the part these facts describe
registers:
  CTRL:    {addr: 0x1000, width: 1}
  PART_ID: {addr: 0x1020, width: 1}
part:
  reg: PART_ID
  decode: {0x10: color, 0x90: mono}
  wake: {reg: CTRL, during: 0x01, after: 0x00, settle_ms: 20}
```

**The signature.** A part whose datasheet gives no register that names it can carry `signature:`, the reset values a `signature` probe asserts. Each row is an `addr` and a `value`, its datasheet page in a comment beside it. A row is a register the part answers in standby, which no table writes to another value, so a configured head answers it too. The behaviour reads the rows from the facts and `check()`s each in `probe()` (§4).

```yaml
signature:
  - {addr: 0x4004, value: 0x1C}   # PLL_DIV reset value, datasheet 9.4
  - {addr: 0x4006, value: 0xB0}   # PLL_MUL reset value, datasheet 9.4
```

The law `chromacity` (`nxs.camera.laws`) gives a camera's part. The part the camera door serves comes first, then the camera node's `chromacity` pin, then `meta.chromacity`. Each `nxs up` and each join record the part each door serves, which the camera node and the capture session read. `nxs generate` pins the part each NXS Pod's door serves on the link's camera node. A door that serves `0` leaves the part to the pin or the facts: a personality without a probe, or a head silent through it.

The part selects the image the camera node publishes, `mono8` for the monochrome part and `rgb8` for the colour one. On the Modalix it also selects the camera door's media bus code. A monochrome camera's door carries `aliensense,monochrome` in the port overlay and streams `Y10` at 10 bits, where the map names the colour part's Bayer order. The overlay takes the declaration's part at boot, so a head that serves another part takes the pin and `nxs compose`.

**The capture table.** The capture host's contract is generated from the cam personalities: one capture-side mode per `capture.table` entry whose mode an NXS Pod program runs. The rows of the cam personalities the product ships come first, ordered by their exposure ceilings, the longest last. A cam personality installed into the store is an extension, and its rows follow. The sensor states what the capture stack must know about it, and the host adds its own facts (lane count, port, virtual channel, lane polarity). One overlay per port and lane count carries the table on both virtual channels. Entries are transcribed from the vendor's capture-side driver where one exists.

**The tuning file and the lane polarity.** A cam personality names no fact of a host. The vendor's ISP override for the capture stack's tuning is the host package's, and so is the lane polarity on a connector. The host package keys both by the model the camera block's description names, `imx335` for `framos,imx335`. The Jetson host package holds the tuning file's URL and digest in its `sensors.yaml`. A `capture` section that names `tuning` or `lane_polarity` is refused, and `nxs personality check` names the key.

```yaml
capture:
  mclk_khz: 24000
  pix_clk_hz: 182400000       # the pixel clock the capture stack books exposure against
  clock_noncontinuous: true   # the sensor gates its clock lane between bursts
  gain: {factor: 16, min: 16, max: 170, step: 1, default: 16}
  hdr_ratio: {min: 1, max: 1}
  exposure: {factor: 1000000, max_us: 683709, step: 1, default_us: 2495}
  framerate: {factor: 1000000, min_fps: 2, step: 1}
  table:
    - {width: 1920, height: 1080, bit_depth: 10, pixel_phase: rggb, line_length: 3448, max_fps: 30, min_exp_us: 13}
```

A mode's table index, the number a capture session names the mode by, is its row's position in the generated table. Nothing declares it, and the booted tree's index wins at run time.

A Jetson port's table carries the rows of one bit depth and one Bayer phase, since the Jetson states the `cam0_table_formats` row. Its capture stack takes every mode of a node in the bit depth and the phase of the node's first mode. On a Jetson port the depth is the one the port's declaration runs: each camera node's `mode`, else the highest mode the port admits. Where two links run two depths, it is the depth of the mode with the longest exposure. An extension's rows set the depth only where the declaration runs no row of a cam personality the product ships. Within that depth the table takes the phase of its row with the longest exposure.

A port of a host that states no `cam0_table_formats` row carries every mode row of its pool. On a Jetson port a row of another `bit_depth` or `pixel_phase` takes no index and boots on no node. A declaration of its mode is refused with the depth or the phase named. `set mode=` with such a mode is refused before any write. The refusal names the table's format, the camera node `mode` that carries another depth, and the modes the table carries: `cam0/A: 2064x1552 RAW12 boots on no row of this port's table (the table carries one pixel format, RAW10, chosen by the declaration)`. Declaring a mode of another bit depth changes the table, so `nxs compose` installs the port's overlay again and asks for a reboot.

A row's rates are the host's. A row that states no `max_fps` tops out at the mode's own ceiling. That ceiling is the lower of the mode's datasheet frame at its line and one camera's lane law on the port's lanes. The lane law is the rate at which one stream of the mode fills the NXS Hub's CSI output. The stream's lines run at the deserializer datasheet's line. That line is the pixels over the bandwidth factor, then the minimum blanking.

The row admits every rate the laws give the mode on the port, and no rate past the sensor's own. Its default rate is 30 fps, never above the mode's own ceiling. The rate the port runs is set at run time, so a change of the declared rate moves no row and asks for no reboot.

`exposure.max_us` is the sensor's own limit. A booted row's exposure ceiling is the smaller of that limit and the frame at the row's default rate less 32 lines of shutter margin. So no consumer's exposure loop asks for an exposure the frame cannot hold.

`clock_noncontinuous: true` says the sensor gates its clock lane between bursts. The clock is continuous when the key is absent. The key names the same fact as the kernel's `clock-noncontinuous` endpoint property (§1.1). The camera's description states it as its `csi_clock` row, which the connection into a host's connector settles.

The serializer's own program writes its CSI block for every mode at its own address, after the NXS Pod's configure (§2.1.1). That block is PHY standby, lanes, packing and doubling, the data-type filter, and the non-continuous clock. A personality writes no serializer register.

**The program settles and the trigger presets.** `program:` carries the waits the family's timing program and the behaviour class use: a standby settle, a release settle, a start settle, per program. `trigger:` carries the register values of each conversion (`freerun`, `fast`), and `sync:` whether the head takes the NXS Hub's trigger pulse. On the map's trigger row a preset named `freerun`, `fast` or `sequential` takes its registry value, 0, 1 or 2. Any other preset takes the next value in declaration order ([Interface Description §4.5](nxs-host-interface.md)). The behaviour class reads them, so a settle is changed in one place.

`program.wake_ms` is the head's wait after its reset release before its first register write, from the datasheet's power-on sequence or the vendor driver's wait there. The serializer pulses the head's reset before the configure of `up` and `join` and waits it out (§2.1.1).

`trigger.timing.pulse_width_is_exposure: true` says the head integrates for the trigger pulse's low time under fast trigger and ignores its shutter register. The CAMERA_HEAD record carries the fact (§4).

Under frame sync the exposure is the pulse's low time plus the sensor's trigger offset. The tool states it as `the trigger pulse's low time`, without a number, and refuses an exposure asked of a synced link.

A personality whose run stores the offset in a `trigger_offset` run value serves it as the read-only row `trigger_offset`, id `TRIGGER_OFFSET_NS` (`0x010F`), in nanoseconds. The value holds at the mode and the line the run achieved. The row names the run value at both of its device-read bounds. A run paints the row's `MIN` and `MAX` from it, and an NXS Pod its `LIVE` too. The IMX900's offset is the mode's GMRWT wait in lines plus 1.55 µs (datasheet 20.7.3). The 1920x1080 mode of a pair at a 9804 ns line therefore reads 28 lines and 1550 ns, 276062 ns.

`limits.fast_trigger` is the fast-trigger timing chart. It carries the data output delay as a fixed time, whole lines and wait registers, and the wait registers that extend the pulse's exposure. The family counts both from the pulse's end edge. The host crops nothing, so a triggered picture ends in as many lines of filler as the output delay has. A mode whose register list states wait registers of its own declares them as `timing.waits`, and the output delay reads them. A datasheet without the chart declares none.

```yaml
program:
  timing_start: {standby_ms: 200, release_ms: 50, start_ms: 600}
  trigger_switch: {standby_ms: 200, release_ms: 50, start_ms: 100}
  stop_ms: 300
  start: {release_ms: 20, start_ms: 100}
  wake_ms: 30
trigger:
  freerun: {trigmode: 0x00, vint_en: 0x1A}
  fast:    {trigmode: 0x0A, vint_en: 0x18}
  timing:  {pulse_width_is_exposure: true}
sync: {takes_trigger: true, text: "XTRIG on the serializer's MFP pin"}
```

**Controls.** For a `generic` family part, `controls:` names the registers a host control writes directly (gain, black level, a test pattern), with the range each accepts. The family derives the control table of a bare head's kernel driver from them (§4). A `sony_imx` part derives its controls from the register vocabulary and the laws.

A `generic` part's stream-enable register is its `standby` control. It states the register's value in standby and its value while streaming:

```yaml
controls:
  standby: {reg: CTRL, min: 0, max: 1, standby: 0, streaming: 1}
```

The `standby` control is the part's stream gate, and it states both values. The configure program leaves the part in standby, so the register tables stop short of the vendor sequence's stream start. The program's start and park write the gate, and the port's schedules run them: after the configure, around a capture consumer's start, and at `nxs down`. The gate is no live parameter, so `nxs describe` does not list it and `set` does not take it. It rides the control table as the `standby` row, with its two values.

A class that declares no `action` and stages no apply writes no gate itself. The compiler gives its program the `action` parameter, the class's configure as the configure and the gate's two values as the park and the start. A class that stages the apply declares its own `action`, and its park and start arms call `stream_gate(False)` and `stream_gate(True)`. The gate's writes come from the facts, as the family composes them.

**A native head.** A head that programs its own sensor and serves the camera door alone declares `chip: native`. The host writes it no register, so `meta.i2c_addr` is 0 and `registers` is empty. Its `limits:` are the map's bounds in physical units, and `limits_source:` names the origin of each. `exposure_min_us` is the exposure's floor and `exposure_margin_us` its margin under the frame. `frame_period_max_us` is the longest frame. `gain_min_mdb`, `gain_max_mdb` and `gain_step_mdb` are the gain range in millidecibels, each a multiple of 100 mdB.

`black_level: {min, max}` is the black-level range in DN at the mode's bit depth. `flips`, `temperature` and `stream_gate` say the head serves that row of the map. Each mode states `timing.fps`, the rate the head runs it at, `timing.line_time_ns`, its line period, and `timing.frame_period_min_us`, its shortest frame. The family refuses a mode without them, and the compiler refuses a head whose limits miss one of the set. `trigger:` and `sync:` name the presets and the pulse as for any head, and `capture:` the capture facts. The map's defaults come from `capture.exposure.default_us` and `capture.gain.default` (§4), and a mode row's Bayer order from its capture row.

```yaml
default_mode: mode_full

meta:
  compatible: acme,cam3
  role: SEN
  chip: native
  i2c_addr: 0
  provenance: ACME CAM3 specification r1.0

registers: {}

modes:
  mode_full:
    geometry: {width: 1600, height: 1200, bit_depth: 10, lanes: 2, rate_mbps: 800}
    timing: {fps: 30, line_time_ns: 10000, frame_period_min_us: 33330}
    mipi: {data_type: RAW10, embedded_lines: 0}

limits:
  exposure_min_us: 10
  exposure_margin_us: 20
  frame_period_max_us: 1000000
  gain_min_mdb: 0
  gain_max_mdb: 24000
  gain_step_mdb: 100
  black_level: {min: 0, max: 1023}
  flips: true
  temperature: true
  stream_gate: true
limits_source:
  exposure_min_us: datasheet
  exposure_margin_us: datasheet
  frame_period_max_us: datasheet
  gain_min_mdb: datasheet
  gain_max_mdb: datasheet
  gain_step_mdb: datasheet
  black_level: datasheet
  flips: datasheet
  temperature: datasheet
  stream_gate: datasheet

trigger:
  freerun: {trigmode: 0}
sync: {takes_trigger: false, text: "no trigger input"}
```

### Rates: the datasheet frame, the lanes and the delivery check

A mode runs at any rate from the kernel driver's minimum to the lower of two ceilings at the line the port runs it at. The kernel driver's minimum is `capture.framerate.min_fps`, or the rate of the longest frame the frame-length register holds where that is higher. The first ceiling is the rate of the mode's recommended frame V_TR. The second is the lane law, the rate at which the port's streams fill its CSI lanes. Under the lane law each line is its pixels at the lane rate over the deserializer datasheet's bandwidth factor, plus the minimum blanking. That is the line a pair runs.

The lane rate is the one the solver settled on the physical connection to the host, the NXS Hub's `csi_rate` (§2.1). Two 2064x1552 RAW10 streams at 60 fps need 4194 Mbps, and two lanes at 2400 Mbps carry 4138. Every two-lane port therefore refuses that pair above 59.2 fps, naming both figures. One such camera on two lanes at 1200 Mbps runs a line of 786 clocks, and its ceiling there is 54.2 fps.

A table-only part runs its mode at the one rate its table sets. One camera runs the longer of the mode's own line and one line at the lane law. A shorter line overflows the deserializer's line memory. Two lanes at 1200 Mbps take 9.89 µs for a 1920x1080 RAW10 line, twice the IMX900's 4.90 µs.

The two heads of a pair read out together. The deserializer's line memory passes each pipe's lines to the CSI output one after the other. So a pair runs the deserializer datasheet's pair line: per head its pixels at the lanes' rate over the bandwidth factor, then the minimum blanking. The pair line is never shorter than a head's own line.

Under frame sync each head converts at V_TR. A synced rate is a whole rate of the range whose trigger frame ends inside the pulse period and that the lanes carry. A rate slower than V_TR's runs a longer frame, where the datasheet guarantees no imaging characteristics. The rate runs.

`nxs up` and a `set` of `sync_source`, `sync_fps` or `fps` then check the rate on the rig. They count two seconds of frames on every camera link through the capture stack and refuse a rate a link does not deliver within 1 %. A first count within 2.5 % under the rate, or any count over it, is counted again for four seconds when every frame arrived. The second count decides.

The refusal names the rate each link delivered and the highest lawful whole rate at or under the lowest: `cam0: 70 fps asked, 68.2 delivered on A, 68.4 on B`, then `- nxs cam0 set sync_source=fsync sync_fps=68`. A delivery under the lowest lawful rate names that rate and says so (`under the 2 fps floor`). `set` puts back what ran before.

On a pair behind an NXS Hub, the NXS Hub's status counts the reads that find its line memory overflowed. `nxs describe` prints the count as `csi.overflow`. No cam personality or trailer record carries a proof.

`nxs describe <camera>` prints the camera's type, and `nxs describe <port>/<link>` prints the same. Its connectors, ports and pins come first, then the parameters `set` takes, each with what it admits, then the programs. The `mode` parameter names the modes, `parameter mode: mode7_1032x776_raw10, mode6_1920x1080_raw10, …, default mode7_1032x776_raw10 (run)`.

A rate outside a mode's range is refused with the range and the law that sets it, `link B: 40 fps is outside 1920x1080 RAW10's 1.50–39.76 fps (the datasheet frame law's range with 2 cameras on 2 CSI lanes)`. On a host whose `<connector>_frame_gap` row bounds the rate, the range starts at the lowest rate the row takes whole. The refusal then names the row, `its floor set by host.cam0_frame_gap`.

A `set` of `mode` refuses a mode the port's table boots no row for.

### Limit sources

A chip's facts file states what the part is: registers, readout modes, timing formulas. Each is traceable to the datasheet or, where the vendor driver is the only public source, to that driver. Every limit declares its origin in `limits_source:`, either `datasheet` or `driver`. The loader refuses a limit with no source, and a source naming no limit. It also refuses a measured operating point in a mode's timing, such as a clean frame or a trigger frame. A cam personality is compiled from its facts file alone.

## 4. Cam personalities and law families

The behaviour module is what the NXS Pod runs. It is a `CamPersonality` class in the same DSL as a click personality ([Click Personality Reference §4.14](nxs-click-personalities.md)). `probe()` is the alive or identity check. `configure()` is the shared init table followed by one block per value of each enum or range parameter a `select()` names. It carries writes, bursts, sleeps, polls, and the arithmetic that turns a staged parameter into a register value (`param()`, `write_wide()`, `store_param()`). It carries nothing else: no law, no host-side hook.

A probe reads and never writes. The NXS Pod runs the program from its top for every action, so a probe's write reruns on the start and the park. The compiler refuses a write in `probe()`, and `nxs personality check` names its register.

A probe stores no run value either. A host that runs the personality itself runs the probe and the body as two spans, each from a fresh load. The body then never reads what the probe stored. The compiler refuses a `store_param()` in `probe()` and names the value.

A personality declares its probe strength in `PROBE_STRENGTH`, what its `probe()` can know of the head, and the image header carries it ([Interface Description §10.1](nxs-host-interface.md)). An `id` probe asserts a register that names the part, a chip ID. A `signature` probe asserts datasheet reset values that no other shipped personality's part shares. A `presence` probe asserts an acknowledge alone, so the part stays unknown. The NXS Pod serves the verdict in `PROBE` at its camera door. A pass reads IDENTIFIED, CONSISTENT or ANSWERS by its strength, and a failed assertion reads MISMATCH, the head of another part.

The compiler refuses a missing strength, an `id` or `signature` probe that asserts no register value, and a `presence` probe that asserts one. `nxs personality check` prints the strength and the values the probe asserts. It refuses a `signature` that passes on the part of another shipped personality of the same door, since it then identifies neither part. Every read of the probe holds there: two checks of one register both hold, and the WHO_AM_I values are alternatives of one read. A read is compared at its own device and width, so a companion's register is another device's. A value asserted under a mask is compared on the bits both masks read, and a companion's prints at its address, `0x0F at 0x0C = 0x49`.

A run is staged by parameter. `mode` and `trigger` are the enums the MODES and TRIGGERS records name. `action` says what the run does. 0 is the whole program: the tables, the timing, the start. 1 is a standby, and 2 a start from standby.

3 is the timing program alone: it writes the staged line and frame periods under standby, then starts. 4 is the apply: it writes the staged `frame_length` and `exposure` in lines and `gain` in capture units, under the sensor's group hold. The NXS Pod converts the map's microseconds and millidecibels to them with the law the CAMERA_MAP record carries. It holds the frame to the running mode's floor and the exposure under that frame by the law's margin. The NXS Pod also runs it once after a configure or a timing run, so the sensor holds the values the map reads. 5 is the trigger conversion of the staged `trigger` value on a running sensor.

The NXS Pod runs 4 for an APPLY commit on the camera door. A GATE commit of the stream row runs 2 to start and 1 to park. A RUN commit runs 0 at the staged row, then 1, so the sensor ends parked ([Interface Description §4](nxs-host-interface.md)).

`line_time` and `frame_period`, in nanoseconds, are the line and frame periods the timing program turns into the sensor's line length and frame length. The program declares their ranges and defaults, the default mode's datasheet line and its recommended frame. Once the run ends the same parameters read back what it achieved: `line_time` as the line length's period and `frame_length` in lines ([Interface Description §6.11](nxs-host-interface.md)). `nxs describe <port>` prints the camera's parameters in effect on its link's NXS line, `line_time` among them, each in its display form. They follow the personality, its mode count and its NXS Pod door's state. Before a run sets a mode the line ends on `no mode`.

```python
from pathlib import Path

import yaml

from nxs.camera import CamPersonality, I2cProfile

FACTS = yaml.safe_load(Path(__file__).with_name("cam1.yaml").read_text())
REG = {name: int(str(spec["addr"]), 0) for name, spec in FACTS["registers"].items()}
MODES = [(name, mode["table"]) for name, mode in FACTS["modes"].items() if "table" in mode]
SETTLE = FACTS["program"]


class Cam1(CamPersonality):
    PROBE_STRENGTH = "id"
    I2C_ADDRS = [int(str(FACTS["meta"]["i2c_addr"]), 0)]
    I2C_PROFILE = I2cProfile(addr_bytes=2, data_width=2, byte_order="big")

    def probe(self):
        self.poll(REG["ID"], 0xFFFF, 0x1616, timeout_ms=200, poll_ms=10)

    def configure(self, config):
        self.declare_parameter("mode", values=list(range(len(MODES))), default=0)
        self.declare_parameter("trigger", values=[0, 1], default=0)
        self.write_table(self.load_table("cam1_init.yaml"))
        self.select("mode", {i: (lambda t=table: self.write_table(self.load_table(t)))
                             for i, (_, table) in enumerate(MODES)})
        self.select("trigger", {0: lambda: None, 1: self._fast})

    def _fast(self):
        self.write(REG["TRIG"], 0x0001)
        self.sleep_ms(int(SETTLE["trigger_switch"]["standby_ms"]))
        self.write(REG["TRIG"], 0x0003)
```

On the connector itself the enable line releases the sensor's reset before its clock runs. `configure()` therefore begins with the part's software reset, where the part has one. A part that answers a wrong identity until that reset polls for any ACK in `probe()`. Its `configure()` checks the identity after the reset.

The behaviour module reads its own yaml for register addresses, presets, and settles, so a fact lives once. A second device on the NXS Pod bus is an I²C companion, `I2C_COMPANIONS`, reached with `dev=` on a write or table. A `write` takes a value as wide as the I²C profile's `data_width` whole, in its `byte_order`, and a parameter patches one byte. Its identity register is checked ahead of `probe()`. An NXS Pod's serializer is not one: the NXS Hub's program owns it.

A **register table** beside the behaviour module is a YAML list of rows. A row is `[reg, value]` (hex or decimal), or `{sleep_ms: N}`, a settle the NXS Pod sleeps between the writes around it. `load_table()` reads it at compile time, and a run of consecutive registers compiles into one burst. The vendor's init table goes into the shared table, each mode's delta into its own. The compiler's report prints the bytes each block costs against the 4096-byte program cap.

The **law family** named in `meta.chip` serves everything the host computes for the sensor. That is the timing law (frame length from the declared rate), and the exposure and gain conversions. It is the standby-wrapped timing program the host writes to a bare head through the link window. It is also the stream start and stop, the alive expectation `nxs up` polls, and the runtime parameters `nxs describe` lists. It is also the apply law of the `CAMERA_MAP` record and the rows the map serves to the kernel driver. For a bare head it is the control table the device tree carries for the universal driver.

`generic` serves a table-only part from its `controls:` and `registers:`. It serves fixed-rate modes, controls written as they are and clamped to their range, and the stream start and stop from the `standby` control. `sony_imx` serves the parts whose registers follow the FRAMOS vocabulary, parameterized by the cam personality's limits, timing, and presets. A family is public code, and a sensor's numbers are data. A part whose gain law is not linear in dB declares no `gain` control, and the capture stack drives exposure alone.

A table-only head with no NXS Pod declares `exposure`, `frame_length` and `gain`, since the host's camera engine opens its image by the camera map. A part with no `gain` control needs an NXS Pod.

A family lives beside the cam personalities, a directory with its code and no facts file: `sony_imx/sony_imx.py`, `generic/generic.py`, `native/native.py`. The tool loads it by path, from the first root of the cam personalities' search path that carries it, a source tree's `cam_personalities/` last (§2.2). The assets carry every family into the store, and `manifest.yaml` lists each file with its CRC-32. A cam personality's node package carries the family its image binds. `nxs install <directory>` brings the family a personality names along from beside it. A family's `bind(descriptor)` returns the family bound to the facts.

A family's `records()` states its own part of the trailer. That part is the id its LAWS record opens with and the payload behind it. It also names the facts key of each timing field of a MODES row and the names its control rows' registers take back. The trailer's codec runs that part as data and names no family and no register. So a family of its own is a directory beside the cam personalities, and `meta.chip` names it like a shipped one. Binding the facts refuses a family name no directory carries.

A family also narrows the parameters a declaration sets on its camera. Its `options(view)` answers the options hook, which every block's own code answers, and the declaration's checks and `nxs describe` ask it. The view is the camera's place in the graph: its declared parameters and the blocks connected to its ports. The `fps` parameter spans the rates the declared mode runs free at. The NXS Hub's range law gives them on an NXS Hub's port, the family's own laws elsewhere. Under the NXS Hub's frame sync the parameter is not declared, since the NXS Hub sets the rate.

**The laws through the peer.** A camera's description carries the laws it publishes for compile time: its family bound to its facts. An NXS Hub's port laws read them through the camera its link carries, `PortView.camera_laws(link)`, and never load the camera's family. The solver and the lone head's laws read a camera's laws through its peer too. `at_lines(lines)` gives the laws at a port that runs a longer line. Every law the family binds answers by its name with its own signature: `fps_ceiling`, `fps_floor`, `export_mipi_contract` and the laws of its parameters.

A family whose rate is a frame length answers the frame laws in its own clock. `line_length(mode)` counts the mode's line in cycles of `line_clock_hz()`, and `line_time_ns(mode)` gives one line's period. `frame_length(fps, mode)` gives the frame a free-run rate takes, and `rate(frame_length, mode)` the rate a frame runs at. `frame_length_floor(mode)` gives the mode's shortest frame, and `check_frame_length(frame_length, mode)` refuses a frame the family's law does not admit.

Every family states `line_time_ns(mode)` and `frame_length_floor(mode)`, since a port stages its line and frame periods in the mode's lines. A family whose modes run at the rate their tables set states these two and answers none of the other frame laws. A family that writes its own apply law states both too, and the port never reads that law's line or floor instead. A camera whose family lacks one is refused in one line that names it, `<compatible> <mode>: its law family states no <law>, and the periods are counted in its lines`.

Behind an NXS Hub the `gain` and `exposure` parameters are the NXS Hub's (§2.1), and the camera's are not declared. The trigger, the line, the black level and the flips are never declared: the frame sync, the graph and `nxs <camera node> set` set them. `nxs.camera.camera_options` carries this share, and each family passes it its own rate law.

`native` serves a head that programs its own sensor and serves the capture cells of the map and its own description, the NXS Camera ([Interface Description §6.12](nxs-host-interface.md)). Its behaviour class declares nothing and marks itself `NATIVE = True`. The compiler declares its run parameters from the facts beside it: `mode`, `trigger` over its presets, `action`, and the `line_time` and `frame_period` ranges. It compiles to the halt instruction and the records, with no probe, no configure and no register. The compiler refuses a `probe()` or `configure()` on it. The family names no alive register, no stream gate write, no timing program and no control row.

The host never uploads such a personality. The head serves the compiled trailer as its description from memory, byte for byte, its `PARAMS` rows and its mode table among its records. The host names the head by it. The host's bring-up commits on the head's map: standby, the mode, the rate, then the stream, and `nxs down` commits standby. `nxs personality records <path> --rom c` prints the cells the head serves, its ROM, as a C header, and `--rom hex` as a hex dump.

The family derives the law from the descriptor's physical limits, and the law names no register, since the head converts in its own logic. A mode's `fps_ceiling` is its declared `timing.fps`, and the floor is the rate of the longest frame, `limits.frame_period_max_us`.

A native head sits alone on a connector, or on an NXS Hub's link with no NXS Pod, its `csi` joined to the link's serializer. Behind an NXS Hub the port's schedule runs the link's serializer steps as for an NXS Pod. The head's camera door answers at the link's camera alias, `0x33` on link A and `0x35` on link B. The schedule commits the head's standby, mode, rate and stream at that door, with no step for an NXS Pod. The NXS Hub's laws judge the head as any camera, and a head whose identity takes no trigger refuses frame sync. An NXS Pod that carries a native head is refused, since the NXS Pod serves its own camera door.

A table-only part has no timing law, so behind an NXS Hub it runs alone, at the one rate its mode's table sets. The bring-up repairs the link as for any head, and then runs the part's start, which writes its stream gate. A part with a frame law gets its timing program there instead.

What the family cannot serve is refused in one line. Another rate answers `link A: <mode> runs at <N> fps only` and names `fps <N>`. A second camera on the port answers `<sensor> runs its mode at one rate and takes no frame sync, so it runs alone on the port` and names `link A alone`.

The **compiled image** is an NXS image whose execution model is `ENTRIES`. It holds the probe and configure programs as bytecode, and its run parameters with their value sets and ranges, 16 at most. It holds the I²C profile (address, widths, byte order), and a descriptor trailer the NXS Pod serves back page by page ([Interface Description §6.11](nxs-host-interface.md)). The NXS Pod reads the `PARAMS` and `CAMERA_MAP` records to serve the map and stores the others without interpreting them:

| Record | Carries |
|---|---|
| IDENTITY | The 64-byte record every image carries: the address, the compatible and the product. Its firmware version and serial read zero in an image. The personality's name is the model its compatible names after the vendor. |
| CAMERA_HEAD | The 16-byte head of a camera: the register and value widths, the identity and alive registers and the default mode. Its flags say whether the head takes the NXS Hub's trigger and whether its pulse width is the exposure. |
| MODES | The index of the `mode` parameter. Per mode its value, geometry, lanes, rate, data type, name and flags (default, triggerable, serializer CSI by the personality). Also the timing facts the yaml declares for it, each field the key its family names. A `sony_imx` mode's are its line length, the datasheet frame length, readout kind and the VINT_EN field, a fixed-rate mode's its rate. A bench's operating points never ride. |
| TRIGGERS | The index of the `trigger` parameter. Per conversion its value and name. |
| RUN_PARAMS | Retired: the record type (11) stays reserved and no compiler writes it. A run stages its values through the graph image and the map's commits, so no host reads it. An image that carries one decodes to the same descriptor. |
| CONTROLS | Per control its register, width, byte order, form, and parameters. A table-only part's stream gate rides as the `standby` row, its parameters the standby value and the streaming value. A host that reads the records back names each register as the family names it. |
| LAWS | The id of the family, which the family declares in its own module, then the family's own payload. A `sony_imx` part's carries the yaml's `limits`. They are the clock, the integration offset, the minimum integration lines, the gain law and ceiling, the HCG floor and the minimum rate. Also the captured wait registers, the shutter floor's waits, and the frame-length deltas by readout kind. Also the fast-trigger chart and the waits a mode states for itself. A `generic` part's carries its minimum rate, and a `native` head's nothing, since its bounds ride `CAMERA_MAP`. |
| PROGRAM | The settles and the repairs the family's timing program applies. A repair is carried by register address, width, byte order, and value. |
| CAPTURE | The capture facts above, entry by entry. Each row's line length and top rate derive from the mode the program runs. The sensor's clock mode rides where it gates its clock. |
| SHIPPED | Retired: the record type (9) stays reserved, no compiler writes it, and every decoder skips it. An image that carries one decodes to the same descriptor. |
| CAMERA_MAP | The camera law an NXS Pod converts a commit with, laid out byte by byte in the [NXS Device Interface §6.1](nxs-device-interface.md). It holds the mode count and the gain factor, then the indices of the twelve run values a commit stages. The 16-byte law head follows them. The head is the gain range and step in capture units, the frame length's capacity and the exposure's floor and margin in lines. One 8-byte law row per mode follows, its line time in nanoseconds and its frame floor in lines. The 16-byte mode-table rows follow, each stating its stream by its CSI-2 data type code, which fixes the mode's depth. The three bounds and the part probe close the record. A mode row's top rate is the rate of the mode's shortest frame, the rate row's ceiling in that mode. A personality whose program stages an apply carries it, with `PARAMS` beside it. A native head's names none of the apply's run values, since the head converts in its own logic ([Interface Description §4](nxs-host-interface.md)). |
| `PARAMS` | The public rows the map serves, which the compiler builds from the law family, one 64-byte row each. A row holds the name, unit, standard id, type, kind, flags, value count, default and values. The map serves the rows verbatim, and a host builds its controls from them ([Interface Description §4.5](nxs-host-interface.md)). |
| `PRESENTATION` | How each `PARAMS` row reads, one 8-byte entry per row in row order: the unit a value shows in, the decimal exponent and the flags. The names of a named row's values follow the entries ([Interface Description §10.1](nxs-host-interface.md)). |
| STATUS | The status probes. Per probe its name, its register (address, width, byte order), whether the value prints as an integer, and whether a non-zero value warns. Also an optional mask and expected value, and the decode table. A probe's description stays in the facts file. |
| PORTS | The ports the personality's device offers, one 32-byte row each: the name, the type and the direction. A cam personality offers its connector `csi`, with `csi.csi` a csi output, `csi.i2c` an i2c input and the gpio inputs `csi.reset` and `csi.trigger`. The record closes the trailer ([Interface Description §10.1](nxs-host-interface.md)). Its value ports beside it are the outputs `line_time` and `frame_period` in ns, `mode`, `gain` in mdB, `exposure` in µs and `state`. Its value input `gain_in` takes a follower edge. Its records input `exposure_in` takes `exposure_us` then `gain_mdb`, u32 each, from one driver. Its `trigger` program commits its trigger row, and no port carries it. |
| `VALUES` | Each output value port the camera door serves as a row, by the row's index, 32 bits wide. They are `line_time`, `mode`, `gain` and `exposure` where the rows exist. The value is the row's live cell ([Interface Description §10.1](nxs-host-interface.md)). |

A cam personality declares no output field, so its image carries no OUTPUTS record.

The MODES and TRIGGERS records name the `mode` and `trigger` parameters by index, never by name. An NXS Pod's camera law stages a run's parameters by index too. So a host that only has the NXS Pod finds a mode's value by name in the MODES record alone. The tool builds the trailer from the yaml at compile time (`nxs.personality.records`). An NXS Pod's records rebuild the facts the laws need on a host that never saw the source.

**The map's rows.** The compiler builds a cam personality's `PARAMS` rows from its law family, then a row for each parameter the program declares with `public=True`. The rows come in this order, each with its id ([Interface Description §4.5](nxs-host-interface.md)):

| Row | Id | Kind | Unit | Reads as | Carried |
|---|---|---|---|---|---|
| `exposure` | `0x0101` `EXPOSURE_US` | APPLY | `us` | `us` | always |
| `fps` | `0x0102` `FRAME_RATE_MFPS` | APPLY | `mfps` | `fps`, exponent -3 | always |
| `gain` | `0x0103` `GAIN_MDB` | APPLY | `mdB` | `dB`, exponent -3 | always |
| `black_level` | `0x0104` `BLACK_LEVEL_DN` | APPLY | `DN` | `DN` | when the law names the black-level register and the program stages it, or a native head serves it |
| `flips` | `0x0105` `FLIPS` | APPLY | | a number | when the law names the flip register and the program stages it, or a native head serves it |
| `trigger` | `0x0107` `TRIGGER` | RUN | | the conversion's name | when the head takes a trigger pulse and the program's `trigger` parameter converts a preset |
| `stream` | `0x0001` `STREAM` | GATE | | `off`, `on` | when the law has a stream gate, which every camera's law has |
| `mode` | `0x0002` `MODE` | RUN | | the mode's name | when the program stages `mode` and `frame_period`, a mode switch |
| `line_time` | `0x0108` `LINE_TIME_NS` | RUN, the graph's (`FLAGS` bit 2) | `ns` | `ns` | with the mode row, when the program stages `line_time` |
| `temperature` | `0x0004` `TEMPERATURE_DC` | APPLY, signed and read-only | `dC` | `C`, exponent -1 | when the law reads the sensor's temperature, or a native head serves it |
| `part` | `0x010C` `PART` | APPLY, read-only | | `unknown`, `color`, `mono` | when the facts declare a part probe or `meta.chromacity` |
| the parameter's name | `0x0000` `CUSTOM` | APPLY | the parameter's | the parameter's | for each parameter declared with `public=True` |

A public parameter is a custom APPLY range row, which a host offers by its name. Its commit holds the value in the row's range and stages it into the parameter's run value with no law. After a run its `LIVE` reads that run value ([NXS Device Interface §6](nxs-device-interface.md)). `declare_parameter` refuses `public=True` on an enum, a run kind, a standard id or a parameter the program does not read.

The `line_time` row is the graph's line, a pair's longest line, which a configure stages over the mode's own. It spans the line time the program declares and defaults to the default mode's line. The graph's owner commits it from the rig's facts before the mode, and a driver offers it read-only ([Interface Description §6.11](nxs-host-interface.md)).

A range row spans the widest range over the modes, and the device paints each mode's own range in `MIN` and `MAX`. The rate defaults to the default mode's fastest, its shortest frame, and the mode row to the default mode. The exposure defaults to `capture.exposure.default_us`, else its floor, held under that frame less the exposure margin. So a driver's control default lies inside the range the map paints. The gain defaults to `capture.gain.default`, else its floor, in millidecibels. The stream row defaults to standby.

Every camera serves the stream row, since its park and its start commit it. `nxs personality check` refuses a camera personality whose camera map serves none, `<name> serves no stream row, and every camera serves one: its park and its start commit it`.

The trigger row lists the conversions the program's `trigger` parameter declares, by the camera family's `TriggerCode` registry: `freerun` 0, `fast` 1, `sequential` 2. It defaults to `freerun`. Under the fast trigger the pulse width sets the exposure, so the device paints the exposure row's `STEP` 0.

The part row reads `unknown` until the device's part probe reads the head. It reads the part the read named after that, and a host takes it over the declared part.

`nxs personality records <path>` prints the rows and how each reads, one line each. The native head of §3.1 compiles to these:

```
  PARAMS (13)  576 B at 258..834
    0 exposure EXPOSURE_US APPLY 10..999980 step 1 us, default 10
    1 fps FRAME_RATE_MFPS APPLY 1000..30003 step 1 mfps, default 30003
    2 gain GAIN_MDB APPLY 0..24000 step 100 mdB, default 0
    3 black_level BLACK_LEVEL_DN APPLY 0..1023 step 1 DN, default 0
    4 flips FLIPS APPLY {0, 1, 2, 3}, default 0
    5 stream STREAM GATE {0, 1}, default 0
    6 mode MODE RUN {0}, default 0
    7 line_time LINE_TIME_NS RUN 10000..10000 step 1 ns, default 10000, the graph's
    8 temperature TEMPERATURE_DC APPLY -32768..32767 step 1 dC, default -2147483648, read-only
  PRESENTATION (21)  91 B at 837..928
    0 exposure us
    1 fps fps, exponent -3
    2 gain dB, exponent -3
    3 black_level DN
    4 flips
    5 stream {off, on}
    6 mode {mode_full}
    7 line_time ns
    8 temperature C, exponent -1
```

Its facts carry no `capture:` block, so the exposure takes its 10 µs floor as its default. The temperature reads `ROW_UNREAD`, the signed cell 0x80000000, until the head has read one.

A shipped image is **sealed**: its bytecode section is AES-128-CTR ciphertext behind a per-image nonce. The firmware decrypts it into the VM's program buffer at load and never serves it back. The trailer, the parameters, and the profile stay plain. A sealed image compiles, uploads, runs, and reports like a plain one.

**On the NXS Pod.** `nxs <nxs-pod> run upload <name>` compiles the cam personality (or takes the image) and lands it in the `CAMERA` socket of the NXS Pod that rides the link. It replaces the image the socket held and persists there. The click personality in the `CLICK` socket keeps auto-loading. `nxs up` runs the port's graph image. The `up` schedule brings the NXS Pod to the declared build, then runs its configure, timing or start, each a commit to its terminal state.

The NXS Pod's own entries write the timing and the stream gate, so the host writes nothing at its head. On a link without an NXS Pod the host runs the same entries from the personality's image, at the head's address.

**Serdes modules.** A serializer's or deserializer's `<chip>.py` keeps the chip-module contract. `descriptor()` returns the facts, and `law_<name>(value)` returns write steps or raises `InfeasibleConfig` naming the nearest achievable alternative. Hooks discovered by name refine the generic actions:

| Hook | Called by | Contract |
|---|---|---|
| `law_readback(readings) -> {parameter: str}` | `describe` | derived parameter values, for example a rate that is arithmetic over two registers |

A chip without a hook lacks the refinement: no registration, no base class. The CLI never clamps silently. `nxs cam0/A set speed=2000` prints the refusal and the suggestion, exit 2.

## 5. Hooks

An NXS Hub directory's hooks are the members of its blocks. Each node type the NXS Hub brings runs one block, which its node package's entry point names (§2.1). The tool calls a block's members at compose, at `nxs describe` and at a scan, and it calls nothing else of the package. The block of the NXS Hub node publishes the port's laws and its scan-time bus operations in its description. The camera family reads both through the root's view.

The sensor's own program is never composed on the host. A link's NXS Pod or bare head runs the head's entries at the slots the NXS Hub's programs name for the link's port. A plan's step is an `nxs.compose.Step`: an entry of the block's runner and its value. A `soft` step's failure lets the order go on.

The host's programs are never a block of the NXS Hub's either. The owner's block adds them to the port's schedules from the host's description ([Interface Description §10.1](nxs-host-interface.md)). The host's `setup` comes before the links, and its `up` and `status` after them. No NXS Hub block, NXS Hub personality or cam personality declares a host program, and no DSL verb names one.

```python
import dataclasses

from nxs.compose import Plan
from nxs.description import from_image, with_port_rows
from nxs.roots import Solved

from . import links, schedules, staging
from .laws import Laws


class Deserializer:
    """The block of an acme,des1 node, over the image of its program."""

    def __init__(self, image: bytes) -> None:
        self._image = image
        self._described = from_image(image)

    def describe(self):
        return dataclasses.replace(with_port_rows(self._described), laws=Laws())

    def options(self, view):
        return {}

    def compose(self, solved: Solved) -> Plan:
        return Plan(runner="vm", address=self._described.identity.address, staging=staging.nxs_hub(solved),
                    resources=links.resources(solved), programs=schedules.programs(solved),
                    fills=dict(schedules.fills(solved)))
```

### 5.1 The block contract

| Member | Called by | Contract |
|---|---|---|
| `describe()` | every command that reads the node's type | the node's description: its ports, its rows, its pins and its laws. The NXS Hub's block takes its program image's records and the port rows of §2.1, with its `PortLaws` as its laws |
| `options(view)` (optional) | `nxs describe`, the declaration's checks and `nxs generate` | an `Option` by row name, what the row offers at the node's place in the graph. `view` is a `BlockView`: the description, the declared values and the blocks connected to each port. Without it each row offers what the description states |
| `compose(solved)` | `nxs compose` and every command that composes a root | the node's `Plan` in the root `solved` reads, an `nxs.roots.Solved`. The plan carries the runner, the address, the image, the staging, the resources, the programs and the fills of each slot. None plans nothing for the node |
| `report(seen)` (optional) | `nxs describe` | the node's `Report` of what the root saw of it, an `nxs.blocks.Seen`: its lines, its findings and its rows at their raw values. Without it the node prints its rows alone |
| `slice_values(description)` (optional) | `nxs compose` and every command that composes a root | the values the node's runner packs in its slice of the port Context, in order, each with its width. A camera's block puts its door's `state` and `probe` first. Without it the slice packs the values `description` names |

The shipped NXS Hub's block runs its program at its own address, staged from the root, with each step's entry at its `entry` row. It holds each link port whose source the root keeps, with the programs of §2.1 and its fill of `up`. A root its owner does not own (`owned` 0) names no file. The link source's block takes a step for each role its program names where the NXS Hub asks that role's slot. Its address step runs at the address it straps, and its report says why the root took its link down.

`nxs compose --dry-run` runs the laws over the plans, prints each port's graph image and writes nothing to a bus. A plan is inert data: the laws judge a request by it, and the port's graph image runs it under a bus lock.

### 5.2 The port laws

The NXS Hub's block publishes its `PortLaws` as its description's laws, and so does the camera family's lone head on a connector. Each law reads the root as its `PortView` gives it: the NXS Hub, its links and the output the owner takes. A law refuses with `nxs.blocks.Refused`, which names the place that declares the value.

| Law | Read by | Contract |
|---|---|---|
| `links()` | the camera family's solve | the NXS Hub's link ports, in its order |
| `refuse(port)` | `nxs compose` and `nxs check`, before a schedule is composed | refuses a shape the NXS Hub's schedules do not bring up, naming the link |
| `modes(port)` | the solve, `nxs check` and the capture table | the mode each camera with none declared runs, by link: the highest mode the port's laws admit |
| `lines(port)` | the solve | the line each link's head runs beside the other link's, by link. On a pair it is the deserializer datasheet's line law |
| `rates(port)` | the solve and `nxs describe` | the rate in mfps by link, 0 for a mode's own rate |
| `range(port, link, mode)` | the camera's rate row and the capture table | the free-run rates the link's camera runs the mode at on the port, from the lowest rate the host's frame gap row takes whole |
| `frame_lengths(port)` | the solve | the frame length in lines by link, 0 where no rate law fixes the frame |
| `pulsed(port)` | the solve | the links whose head takes the NXS Hub's frame-sync pulse |
| `channels(port)` | the solve | each link's virtual channel on the output the owner takes |
| `addresses(port, link)` | the solve, `nxs describe` and `nxs generate` | an `Addresses`: where the owner reaches the link's source, its NXS Pod's door, its camera's door and its head |
| `stands_in(port)` | the solve | whether a lost link of a pair of one kind takes the other link's stream |
| `caps(port, link)` | the capture file of the link | the link's capture caps: the mode's capture index and rate, and the crop and exposure a trigger fixes |
| `probe()` | `nxs generate` and the scan | the NXS Hub's `PortProbe` (§5.3), None for none |
| `serves(port)` | the capture table and `nxs generate` | each camera a link may present while one boot table stands, a `Served` of its facts, in the NXS Hub's order |
| `lane_ceiling(lanes, mipi)` | the capture table | one camera's lane law: the rate one stream of the mode's `MipiContract` fills `lanes` lanes at, None where it has none |
| `sync_rates(view)` | the NXS Hub's `options` and the solve under frame sync | the whole rates frame sync runs the port's cameras at, from the lowest rate the host's frame gap row takes whole |

### 5.3 The scan-time bus operations

The NXS Hub's `PortProbe` is the tool's writes on the port's bus at scan time. No operation is an entry of the NXS Hub's image. Each runs at the address its caller hands it: the NXS Hub's pin, else its strap. A bus reads with `read(addr, header, length)` and writes with `write(addr, data)`, and a failed transfer raises `OSError`. Its `device` names the device it stands for, None for a scripted bus that stands for none.

| Operation | Called by | Contract |
|---|---|---|
| `window(bus, link, address)` | `nxs generate`, `nxs describe` and the NXS Pod alias check of `nxs compose` | a context manager that opens link `link`'s window so the parts behind it answer, and closes it at exit |
| `isolate(bus, link, address)` | `nxs generate`, on a port with two locked links that is not up | a context manager that holds every other link off, so what answers is the link's, and restores the links at exit |
| `listen(bus, link, address)` | `nxs generate`, on a port that is not up, before it holds the other links off to read a link the NXS Hub runs off | optional: a context manager that puts link `link` to listen at a serializer's strap defaults, as a bring-up does, and restores the link at exit. A block without it leaves the link as it runs |
| `give_back(bus, address)` | `nxs generate`, before it reads the locks of a port that is not up and after each isolation | optional: gives back the links an isolation held off and never restored, as a killed run leaves them. It returns the links that locked before the isolation and do not lock now, each a line of the scan. The NXS Hub's probe keeps what an isolation found under the bus's `device` until those links lock again. An `OSError` it raises ends the give-back alone, and the scan reads the locks |
| `locked(bus, address)` | `nxs generate` and `nxs describe` | each link's lock by link name, None where the part reports none |
| `off(bus, address)` | `nxs generate`, after it reads the locks | optional: the links the NXS Hub runs off, as a bring-up of the other links leaves a link no declaration names. On a port that is not up, the scan reads each such link that does not lock with the other links held off. A block without it runs every link |

### 5.4 Frame sync and gain

`nxs describe` judges a declared `gain`, the NXS Hub node's or a connector camera node's, by the laws `nxs up` holds before its first bus write. Under frame sync the gain locks a pair of one sensor kind that takes the pulse. In free run it locks the camera links with a declared `exposure`. Each head then takes it by the gain law its personality's `CAMERA_MAP` record states. A gain below the floor, past the ceiling or between two steps is refused naming the gains that fit.

`nxs up` writes the gain in the `up` schedule of the port's graph image, after the frame sync and before the frame count. Every head takes it as a GAIN commit in millidecibels: an NXS Pod's head on its camera door, a bare head on its camera block.

Under frame sync the NXS Hub's generator runs one pulse per frame over the free-running port. The port's `up` schedule then converts the synced heads, before the host counts their frames. An NXS Pod's head converts by a RUN commit of the `fast` preset on the link's map, its NXS Pod running the personality's trigger entry. No window moves, so both links keep their video. A bare head converts by a commit of its trigger row on its camera block. The commit goes through the NXS Hub's broadcast window at the head's own host address.

The `free` schedule turns the generator off, and an NXS Pod's head returns by a RUN commit of the `freerun` preset. A bare head returns by its camera block's trigger row, which the same schedule commits.

### 5.5 The options

| Member | Called by | Contract |
|---|---|---|
| `options(view)` of the NXS Hub's block | `nxs describe`, the declaration's checks and `nxs generate`, for the NXS Hub node | an `Option` by row name, what the row offers at the NXS Hub's place in the graph. Under frame sync the rate takes the whole rates `sync_rates` gives, and the gain takes the gains every camera on the links serves. Each CSI output's lanes are the ones the host port it feeds takes, and its lane rate runs up to the lower ceiling |

## 6. Carrier defaults

The NXS Hub directory's carrier defaults, `carrier.yaml`, name the chain its carrier connects by default, each port keyed by its `carrier`. Its ports are the host's connectors, each one deserializer on one host bus with its CSI geometry, and its links are the chains behind them. It is the fallback where no declaration exists. On a deployed host the declaration's nodes are the address space: the host's connectors, the NXS Hub node on each and the cameras behind it. Commands name the connector and the link (`nxs up cam0`, `nxs up cam1/A`). `nxs generate --freeze` writes the camera chains a bench found into the declaration as nodes.

```yaml
ports:
  "0":
    carrier: acmerig/cam0
    i2c_bus: /dev/i2c-1        # prefer a stable udev alias where the platform has one
    des_compatible: acme,des1
    csi_lanes: 4
    links:
      "0": {name: A, compatible: "acme,cam1", ser_compatible: "acme,ser1",
            des_window: 0x11, csi_vc: 1, capture_id: 0,
            nxs_pods: [{alias_addr: 0x32}]}
      "1": {name: B, compatible: "acme,cam1", ser_compatible: "acme,ser1",
            des_window: 0x12, csi_vc: 0, capture_id: 1,
            nxs_pods: [{alias_addr: 0x34}]}
default_port: 0
```

Compatibles are the socket keys: an NXS Hub directory supplies its chips' facts files, and the installed cam personalities supply the sensors'. Replacing a deserializer therefore edits the carrier defaults or the NXS Hub node's `type` in the declaration. It also takes the node package of an NXS Hub that covers that part. The actions do not change.

Every link carries its `nxs_pods`: the NXS Pod connected between serializer and camera on the same link. The NXS Pod door answers the host at a translated I²C address (`alias_addr`), and the camera door one above it. So several NXS Pods behind one NXS Hub answer apart.

The declaration states the same chain as nodes. A camera node's `type` is its cam personality's compatible, and its parameters pick the mode and the rate. Each NXS Pod is an NXS Pod node between its camera node and the link's serializer node, which feeds the link. The NXS Hub's `csi_lanes` pins the two lanes the host's `cam0` carries, which the solver would settle unpinned:

```yaml
nxs: "1.4"
nodes:
  host:
    type: jetson
  nxs-hub-cam0:
    type: 'acme,des1'
    parameters: {csi_lanes: 2}
  nxs-pod-cam0-a:
    type: nxs-pod
    parameters: {alias: 0x32, door: 0x33}
  ser-cam0-a: {type: 'acme,ser1'}
  nxs-pod-cam0-b:
    type: nxs-pod
    parameters: {alias: 0x34, door: 0x35}
  ser-cam0-b: {type: 'acme,ser1'}
  camera-cam0-a:
    type: 'acme,cam1'
    parameters: {mode: mode_full, fps: 30}
  camera-cam0-b:
    type: 'acme,cam1'
connections:
  nxs-hub-cam0.csi: [host.cam0]
  camera-cam0-a.csi: [nxs-pod-cam0-a.head]
  camera-cam0-b.csi: [nxs-pod-cam0-b.head]
  nxs-pod-cam0-a.ser: [ser-cam0-a.csi]
  ser-cam0-a.gmsl: [nxs-hub-cam0.gmsl.A]
  nxs-pod-cam0-b.ser: [ser-cam0-b.csi]
  ser-cam0-b.gmsl: [nxs-hub-cam0.gmsl.B]
```

The declaration states no window or virtual channel. The NXS Hub personality's program derives them, and no parameter states another ([Integration & Operation Manual §5.1](nxs-integration-manual.md)). An NXS Pod's `alias` and `door` parameters follow the link's letter, as `nxs generate` writes them. Each connector line is one cable, which pairs each output member, or bus member, with the input member it feeds. The source of `nxs-hub-cam0.csi.i2c`, here the host's `cam0.i2c`, owns the NXS Hub's bus. An NXS Module whose `mezz` connector joins the `mezz` connector owns it instead, and this host is then a passive host (§1).

`nxs-module` names a bare NXS Module. Its ports come from the contract: the `mezz` connector, a `serial` input, a `can` bus and a `usb` output. The connector carries the `mezz.csi` input and the `mezz.i2c` bus.

A module personality is a node type too, its ports those its image's `PORTS` names and its pins an NXS Pod's, `address`, `serial` and `firmware`. It is a loop that names the model it runs by name and hash, `MODEL = Model("detector", "<sha256>")`, and its image carries both as the MODEL record ([Interface Description §10.1](nxs-host-interface.md)). The assets carry the model under `personalities/models/`. `nxs personality check` refuses a personality whose model the installed assets lack or carry with other bytes, and `nxs compose` refuses an NXS Pod's personality the same way.

With more than one NXS Pod behind an NXS Hub, an NXS Pod's `alias_addr` and the address above it reach that NXS Pod alone. They are never an address another NXS Pod straps, and never another NXS Pod's alias pair. The alias itself is never the address the NXS Pod straps, which answers on every link. Otherwise the load refuses the carrier defaults, naming the NXS Pod.

In the declaration an NXS Pod's `alias` parameter is the one the NXS Hub personality names for its link (`link_aliases`). That is 0x32 on link A and 0x34 on link B. Its `door` parameter is the address above it. Its `address` pin names the address it straps. On a link whose camera node has no NXS Pod, the host runs the same sealed image at the head's address.

A bare head behind an NXS Hub takes the pin `host_address` beside its `address`. The link's serializer then translates the host address to the address the head straps, in place of the link's `head` alias. A host address another device on the port answers at is refused. A booted capture node still at another address is the reboot the compose asks for. A camera on an NXS Pod, an NXS Camera and a camera on a connector take no `host_address`.

A synced pair that runs one gain states a value connection, from the leader's `gain` into the other camera's `gain_in`:

```yaml
connections:
  camera-cam0-a.gain: [camera-cam0-b.gain_in]
```

The executor's tick in `nxsd` copies the leader's gain into the follower's head while both links are up, once a look when the two differ. The NXS Hub's law judges whether the pair runs one gain. `nxs generate` writes no such connection, so the declaration takes the line above by hand. That value connection joins two cameras of one port, and a port takes one. The copy needs a camera door on each of the two, an NXS Pod's or an NXS Camera's. With a bare head in the pair each camera runs its own exposure loop, and `nxs compose` says so.

## 7. Validation

Five gates, in the order they catch:

1. **Strict parsing.** `nxs-hub.yaml`, the carrier defaults and the facts files reject unknown keys and malformed values at load. The refusal names the offending file and key. A limit names its source, `datasheet` or `driver`, and a mode's `sony:` row names its section. A chart names captured wait registers only. The loader validates a table row's register and value against the profile's widths. It refuses a wider value rather than masking it on the bus.
2. **The compiler.** `nxs personality check <dir> -o <name>.nxs` compiles the cam personality with no device and prints the budget. The budget is bytes per block, the dispatch overhead per `select()`, the trailer against its cap. The compiler refuses a host-side hook on a camera class and a program over the cap. It also refuses a `mode` value set that does not cover the offered modes in order. It refuses a class but a native head's that declares no `I2C_ADDRS`, naming the facts' `meta.i2c_addr`. The NXS Pod runs a head at its image's address alone.

   Without `-o`, `nxs personality check <dir>` compiles the image `run upload` sends and writes no file. It checks the schema, the behaviour module beside the yaml, and a table file for every offered mode. It prints `ok` only for an image under the 8192 B cap. A source `run upload` refuses, such as a module with no behaviour class, is refused with the upload's line. `nxs personality records <path>` prints the trailer records a cam personality compiles to, record by record, with the `PARAMS` rows one per line. The path is a directory, one file of a pair, a compiled `.nxs` or an installed name, and `--hex` adds each record's bytes.
3. **Laws at compose time.** Every family law fires before the first byte goes to the bus. `nxs compose --dry-run` runs the whole solver with no hardware and prints each port's graph image.
4. **The forbidden scan.** The solver scans every composed stream against each chip's `runtime_forbidden` set, and a hit refuses it.
5. **Golden sequences.** An NXS Hub directory may pin byte-exact reference streams (`golden:` in `nxs-hub.yaml`) and test that the solver reproduces them. The test compares the host's serdes stream write for write. It also compares the compiled image's sensor write stream against the captured full-chain program's sensor writes. That is the regression anchor for a bring-up proven on hardware. The NXS Hub directory's own test suite runs the comparison.

Then prove the personality on the bench the way any camera bring-up is proven. Run `nxs describe <port>`, then `nxs <nxs-pod> run upload <name>`, `nxs up <port>` and `nxs describe <port>`. `nxs up` counts two seconds of frames on every camera link and refuses a rate the rig does not deliver. So a mode that comes up delivers its rate on this rig.

Lock bits on serializer links routinely read locked while frames are not delivering. So judge streams by delivered frames over time, never by a lock register alone. A sustained run over minutes, not seconds, records the camera node's topics with `ros2 bag record`.

## 8. Stability

The NXS Hub directory contract holds within one product MINOR. `nxs-hub.yaml` names the release it is built for in `nxs:`, the product's `MAJOR.MINOR`. The 1.1 and 1.2 previews carry no compatibility (Device Reference, versioning). From SDK 1.3 the contract holds the block contract of §5.1, and `PortLaws` and `PortProbe` with every member §5.2 and §5.3 name. The contract also holds `CameraLaws`, the names `nxs.camera` exports, the `nxs-hub.yaml` keys, the chip YAML schema and the table row grammar.

A PATCH release adds only optional keys and optional members, and never invalidates an existing NXS Hub directory. A MINOR release can change any part of the contract. The schema refuses an `nxs-hub.yaml` built for another release, naming its own.

The behaviour DSL follows the [Click Personality Reference §6](nxs-click-personalities.md). Additions never invalidate a source, and a compiled image is bound to its image format. The trailer grows by new record types that an older tool skips.
