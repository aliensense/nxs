---
name: nxs-generate-personality
description: >
  Generate an NXS personality from a datasheet: a click personality for a
  sensor on an NXS Pod's mikroBUS socket (I²C, SPI or UART), or a cam
  personality for a CSI-2 image sensor on a camera NXS Pod or on the host's
  camera connector. Use when a user names a sensor IC, a mikroE Click
  board or a camera module, hands over a datasheet, a vendor setting file
  or a kernel driver, or when nxs answers that nothing installed
  describes a node's type.
allowed-tools: Read WebFetch WebSearch Write Bash Glob Grep
argument-hint: "[part number, Click board or datasheet URL] [setting file or driver source]"
---

# Generate an NXS personality

A personality is a sensor's datasheet in code. `<name>.yaml` holds its facts, `<name>.py` the behaviour the NXS Pod runs, and a camera's register tables sit beside them. The installed `nxs` tool compiles the directory into an image. The NXS Pod runs the image, and the host reads the image's records to judge a declaration, build the controls and generate the device tree.

## The kinds

| Kind | The part | Reference |
|---|---|---|
| click | a sensor on an NXS Pod's mikroBUS socket: I²C, SPI or UART at 3.3 V | `references/click.md` |
| cam | a CSI-2 image sensor behind a serializer on a camera NXS Pod, or on the host's camera connector | `references/cam.md` |

Classify the part from `$ARGUMENTS`, then read the kind's reference in full before you write a file. The reference carries the inputs, the files and their templates, the kind's own checks and its card. A part of neither kind ends the run with the NOT EXPRESSIBLE card.

This skill writes no NXS Hub and no host package. A deserializer, a serializer, a carrier or a host ships with the SDK as a node package of its own. A request for one ends the run with one line that says so and names `nxs describe <type>` for what is installed.

## The rules of every run

- **Resolve, don't ask.** Every choice is a fact of a document in hand, a fact of the board the part sits on, or a rule of the kind's reference. Ask only when a required fact is absent from every document. State a judgement call in a comment beside the fact it concerns.
- **Facts come from the documents in front of you.** They are the datasheet, the vendor's setting file or driver source, and the board's own materials. A value none of them states stays out of the personality. Never invent a register value: every table row comes from the vendor's sequence, in its order, sleeps included.
- **Name the provenance.** The personality names every document it was written from: a datasheet by its document id and revision, a source file by its repository, tag and licence.
- **The probe states what it can know.** Every personality declares `PROBE_STRENGTH`, and its `probe()` asserts the identity value its datasheet gives, the section cited beside it. An `id` probe asserts a register that names the part, and a `signature` probe asserts datasheet reset values no other shipped personality's part shares. A `presence` probe asserts the acknowledge alone, for a part whose datasheet pins no readable value. Declare the strongest the documents support.
- **Never copy a shipped personality.** The tool may ship a personality of the part you are writing. Do not open, copy or adapt it, whatever the prompt says about it. The shipped one is the yardstick the result is compared with on the bench, and a copy proves nothing. A part whose documents cannot be retrieved gets the NOT EXPRESSIBLE card, never the shipped personality. A law family (`generic`, `sony_imx`, `native`) and a click family base (an underscore module) are code a personality uses, not personalities.
- **Stop on what the surface cannot express.** The documented surface is the released references and what the installed tool reports. When the part needs a construct neither documents, or a compile answers `not yet supported`, end the run with the NOT EXPRESSIBLE card. Do not reverse-engineer the compiler by experiment: no field-to-wire test matrices, no probe modules, no reading its source. Ship no workaround that leans on behaviour the references do not state, since behaviour that happens to work is no contract.
- **Stop on a gating fact you cannot read.** When the section that decides a required behaviour is missing or does not extract, name it on the NOT EXPRESSIBLE card. A personality built on an assumed default ships a fault that surfaces only on hardware.

## Step 1: Read the references

The released references are the contract:

```
find docs nxs/docs -name 'nxs-*-personalities.md' 2>/dev/null
```

It prints the Click Personality Reference and the Cam Personality Reference in an SDK checkout, or in a session started in the folder above an `nxs/` clone. When it prints nothing, look for them beside the installed package (`python -I -c "import nxs, os; print(os.path.dirname(nxs.__file__))"`), else stop and name the missing file. Run Python one-liners isolated (`-I`): from the folder above an `nxs/` clone, a plain `python -c` imports that folder in place of the installed package. The references win where they and this skill disagree.

The tool is `pip install aliensense-nxs`, then `nxs install <package> …`: `camera sensor` for a cam personality, with `sony-imx` where its law family is `sony_imx`, and `sensor` for a click personality. When `nxs` does not run, stop and name those two commands.

The installed tool answers the rest, as a black box:

- `nxs personality check ./<name> -o <name>.nxs` judges the directory against the schema, compiles it with no device and prints the budget. A refusal names the file and the key.
- `nxs personality records ./<name>` prints the records the image carries: the parameters and how each reads, the outputs, the ports.
- `nxs describe <type>` prints what a node of an installed type offers.
- The JSON schemas of the facts files ship in the package's `schemas/` directory: `python -I -c "import nxs, os; print(os.path.join(os.path.dirname(nxs.__file__), 'schemas'))"`.

## Step 2: Write the files

Write `./<name>/` where the user works, never into the installed package, which the next reinstall wipes. `<name>` is the part number in lower-case letters, digits and underscores, without the vendor's prefix. It names the silicon or the module whose datasheet defines the protocol, never the carrier board. A name the prompt gives wins for the directory, the files and the class, and the part number then stays in the docstring and the provenance. An installed personality resolves before a shipped one of the same name, so a part-number name takes the place of the shipped personality once installed.

The kind's reference gives the files, their shape and the templates.

## Step 3: Check

```
nxs personality check ./<name> -o <name>.nxs
nxs personality records ./<name>
```

Fix the files and run the check again until it passes. A click part compiles once per declared bus. Then run the kind's own checks, the ones the compiler cannot see.

## Step 4: Report

Print the kind's card exactly, filled from the files you wrote, and nothing else. When the part is not expressible, write no file and print this card instead, one `missing` block per gap:

```
nxs personality: <name> — NOT EXPRESSIBLE

  part      <chip> — <interface in one line>
  needs     <the bus behaviour the datasheet requires>
  missing   <the construct that does not exist; quote the exact CompileError when one was raised>
  closest   <the nearest documented construct and why it falls short>
  unblock   <the smallest extension that would cover this part>
```

## Where the personality goes

`nxs install ./<name>` copies the directory into the host's personality store, where a node of the part's type resolves, and `nxs compose` brings the declaration up with it. An agent that reaches the host through its MCP server passes the files to the server's `personality` tool, which checks them. The server's `install` tool takes the same name and files into the store.
