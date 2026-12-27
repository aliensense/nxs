---
name: nxs-generate-host
description: >
  Generate the declarative half of an NXS host package from a SoM's and a
  carrier's documents: host.yaml with the machine's claim and its camera
  connectors' limits, the boot overlays as templates, and the system files
  the install writes for the operator. Use when a user names a Linux
  board or a carrier that no installed host package claims, or hands over
  its device tree sources, its CSI-2 receiver's limits or its vendor's
  camera overlay.
allowed-tools: Read WebFetch WebSearch Write Bash Glob Grep
argument-hint: "[SoM and carrier] [device tree source, overlay or receiver documents]"
---

# Generate an NXS host package

A host package states one host type to the tool, and it is data first. `host.yaml` holds the machine's facts and its camera connectors' limits. The templates under `boot/` render each port's device-tree overlay, and the files under `system/` are what `nxs install` writes for the operator. Its Python holds only the vendor steps the data cannot state. This skill writes the data, and the slot function where a template needs a value no fact states.

## The rules of every run

- **Resolve, don't ask.** Every value is a fact of a document in hand, the six of Step 1 and what the user hands over. Ask only when a required fact is absent from every document. Where nobody can answer, leave the key out, name the gap in a comment and in the card's `left` line. State a judgement call in a comment beside the fact it concerns.
- **Facts come from the documents in hand.** A limit none of them states stays out of the package. Never widen a connector's row past what the receiver's documents give, since the laws refuse a declaration against these rows.
- **Name the provenance.** A comment above each section of `host.yaml` names the document it was written from. A manual is named by its document id and revision, a source file by its repository, tag and licence.
- **Never copy a shipped host package.** The SDK ships the Jetson's, the Modalix's and the generic Linux host's packages. Do not open, copy or adapt one, whatever the prompt says about it. A shipped package is the yardstick the result is compared with, and a copy proves nothing. The released Host Packages chapter is the contract, and its examples are no package to copy.
- **The claim states what the machine shows.** `claim` names a file only that SoM's image installs, or an entry of `/proc/device-tree/compatible` the vendor's tree gives. A claim that matches another board claims it too.
- **Stop on what the surface cannot express.** The documented surface is the released Host Packages chapter and what the installed tool reports. When the host needs a key the chapter does not name, end the run with the NOT EXPRESSIBLE card. Do not read the tool's source to find one.

## Step 1: Read the references

A host's author holds six documents, and the run writes from them and from the SoM's and the carrier's manuals the user hands over:

- the released Host Packages chapter of the host interface, the contract
- this skill
- the binding documents of the host's kernel package, which state each device-tree property its drivers read
- the board's base device tree, which the package keeps as `fixtures/base.dts`
- the board's facts page: the carrier's layout, the lane count, the rate ceiling and the receiver's limits as measured on the bench
- the standard bindings of the SoC tree that the overlays use, as Linux's `i2c-mux-gpio`, `gpio-hog` and video-interfaces bindings

The facts page also names the machine's release, serial and model files, the operator's system files, the encoders and the frame library. A fact none of the six states is left out, as the first rule says.

The chapter is found with:

```
find docs nxs/docs -name 'nxs-host-interface.md' 2>/dev/null
```

It prints the host interface in an SDK checkout, or in a session started in the folder above an `nxs/` clone. Read its Host Packages chapter in full. When the file holds no such chapter, stop and name it. Run Python one-liners isolated (`-I`), so a folder above an `nxs/` clone does not shadow the installed package.

The tool is `pip install aliensense-nxs`, then `nxs install camera`. When `nxs` does not run, stop and name those two commands.

## Step 2: Write the files

Write `./<host>/` where the user works. `<host>` is the node type a declaration names, in lower-case letters and digits, the SoM's short name.

| File | Holds |
|---|---|
| `host.yaml` | `host`, `nxs`, `product`, `fallback`, `claim`, `release`, `serial`, `model`, the `connectors` or `discover`, `buses`, `rows`, `boot`, `system_package`, `system`, `frames`, `nodes`, `programs`, `encoders`. A key stands where a document gives its facts |
| `__init__.py` | the package's module: its docstring, `The <SoM> host package: …`, and `BLOCK = host_block(__file__)` with `host_block` from `nxs.host.block` |
| `boot/port.dts` | the port overlay's root template |
| `boot/<child>.dts` | one file for each child the root joins, named in `boot.templates` by the hole that joins it |
| `boot/<name>.dts` | each overlay every port lays beside its own, named in `boot.shared` |
| `system/<file>` | each file `nxs install` writes, a template whose one hole is `$operator` |
| `slots.py` | the slot function, only where a template needs a value no fact states as it stands |
| `fixtures/base.dts` | the board's base device tree as handed over, with the shared overlays' nodes in it. The conformance run applies each port's overlay alone to it |

A connector's `rows` keys are the row suffixes the chapter lists, and a connector's `boot` holds the facts its templates take. A machine whose camera buses appear at run time names `discover` with a pattern in place of `connectors`. `programs` lists only roles the vendor's documents give a step for. Write them in the tool's order, `setup`, `boot`, `up`, `recover`, `view`, `install`, since the host's page prints the list as written.

A template's hole is `$name` or `${name}`, and `${name?}` keeps its line only where the name has a value. A port's values are its name (`port`), its settled rows by their suffix (`lanes`, `rate`), its connector's `boot` facts and the host rows. The child `mode` joins once per row of the port's capture table, and `channel` once per stream. Every other child takes its rows from the slot function. The slot function is `slots(package, solved) -> (values, rows)`, and the chapter's table of members states what `solved` holds. It gives a value derived from the port's, as a link frequency from the rate, as well as a value per stream or per mode.

A compiled overlay keeps each label and the order of its fragments, so the labels and the order are part of the package. Label the routing node's sink endpoint of place k `nxs_<port>_s<k>`, the stream node's endpoint `nxs_<port>_door_s<k>` and the routing output `nxs_<port>_out`. Label the bus overlay's mux `nxs_cam_i2cmux` and its branches `nxs_cam0_i2c` and `nxs_cam1_i2c`.

The port overlay's fragments follow the capture chain, then each stream's raw input by virtual channel, then the receiver's input `csiN0in`. The routing node and the mux branch's stream nodes come last. On the Modalix the chain is `csi`, `mipi_dphy_rx`, `axi_vdma`, `v4l2vdma` and `v4l2video`. A stream's node states `aliensense,passive` before `aliensense,monochrome`.

The slot function imports the standard library and two modules of the tool alone. `nxs._generated_constants` holds the contract's tables `NxsMap` and `Personality`. `NxsMap.ClockMode` has `CONTINUOUS` and `NON_CONTINUOUS`. `Personality.SensorPart` has `UNKNOWN`, `COLOUR` and `MONO`, and a stream's `part` is one of their numbers.

`nxs.records.fields` holds `mode_entries`, `depth_of` and `mode_cells`. `mode_entries` reads a head mode table into one mapping per mode. Its keys are `width`, `height`, `lanes`, `rate_mbps`, `data_type`, `flags`, `max_fps_milli`, `value` and `phase`, with the code's `bit_depth` and `pixel_bits`. `phase` is the camera map's code, 0 to 3 for a Bayer order and 0xff for none, the code a binding's mode cell takes. `depth_of` answers a data type code's sample depth and refuses a code the contract does not name. `mode_cells(rows, rate_mbps, lanes, where)` gives a passive node's six `aliensense,modes` cells per mode, its width, height, depth and phase at the given lane rate and lanes.

## Step 3: Check

Load the package as the tool reads it:

```
python -I -c "from pathlib import Path; from nxs.host.package import HostPackage; p = HostPackage.of(Path('<host>')); print(p.name, [c.name for c in p.connectors()])"
```

A refusal names the file and the key. Fix the file and load it again until it prints the type and the connectors. Then list each template's holes, and check that a fact, a port value or the slot function fills each one:

```
python -I -c "import sys; from nxs.host.template import holes; print(sorted(holes(open(sys.argv[1]).read())))" <host>/boot/port.dts
```

## Step 4: Report

Print this card, filled from the files the run wrote, and nothing else:

```
nxs host: <host>

  machine     <SoM and carrier> — claim <the file or the compatible>
  release     <the release file> — stack <the word>
  connectors  <name>: <lanes> lanes, <rate span> Mbps, <stream places> streams (one line each)
  boot        <templates> — shared <overlays> — slot function <yes or no>
  system      <each installed path>
  frames      <source>, depth <n>
  sources     <each document: id and revision, or repository, tag and licence>
  left        <each vendor step the data cannot state: the loader, the programs>
```

`left` names each part the data cannot state and the vendor's code carries: the boot loader, the programs, and the frame library with its data. In the source tree the package lands in `sdk/hosts/<host>/` with its `host.yaml`. Its frame library lands in `src/nodes/<host>/` with `frames.cmake`, which defines it, and `cross-build.json`, which states its cross build's inputs (the chapter's Frame sources). It names each file the package ships that no key of `host.yaml` reads, as a middleware profile beside the modules. It names a connector table that holds for one carrier alone, where the claim cannot tell the carriers apart.

When the host is not expressible, write no file and print this card instead, one `missing` block per gap:

```
nxs host: <host> — NOT EXPRESSIBLE

  machine   <SoM and carrier>
  needs     <the fact or the step the documents require>
  missing   <the key the chapter does not name; quote the exact refusal when one was raised>
  closest   <the nearest documented key and why it falls short>
  unblock   <the smallest extension that would cover this host>
```
