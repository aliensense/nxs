---
name: nxs-set-up-robot
description: >
  Set up a whole robot on NXS 1.4.0 from the words of the person who builds
  it: write suite.yaml for its host, NXS Hubs, NXS Pods, cameras and Clicks,
  check it, apply it and read whether each camera and sensor runs. Use when
  a user says what their robot has and wants it running on a Jetson or a
  SiMa.ai Modalix, or asks why a camera or a link of such a robot is down.
allowed-tools: Read Write Edit Bash
argument-hint: "[what the robot has: host, NXS Hubs, cameras, Clicks, rates]"
---

# Set up a robot with NXS 1.4.0

The host is set up with the [Jetson](https://aliensense.github.io/nxs-docs/v1.4.0/guides/deploy-jetson/) or the [Modalix](https://aliensense.github.io/nxs-docs/v1.4.0/guides/deploy-modalix/) deployment guide, and `nxs --version` starts with `nxs 1.4.0`.

**Not on this page:** a lidar such as a Livox, a Raspberry Pi as the host, and an NXS Pod on a CAN bus. If the robot has one of these, set up the rest and tell the builder what is left.

You write one file yourself, `/etc/aliensense/suite.yaml`. No person and no command writes it for you. Then you check it, apply it and read the result.

## 1. Read the builder's words

- **Host**: a Jetson is `jetson`, a SiMa.ai Modalix is `modalix`.
- **NXS Hub**: the board on a camera connector of the host, `cam0` or `cam1`. A robot has one or two.
- **Link**: each NXS Hub has two cables, A and B. A link carries an NXS Pod, or a bare camera.
- **NXS Pod**: the box that holds a camera, a Click (a small board with a sensor), or both.

If the words leave out a connector or a link, run `nxs generate --dry-run --json` on a Jetson. It changes nothing and names what answers: `nxs-pod-cam1-a` is on `cam1`, link A. Do not take the Click from it: a new NXS Pod reports the one from the factory, and no camera.

**If that scan names another kind of camera than the builder does, the wrong camera may be plugged in.** Keep the builder's kind in the file. At the end, say which kind the scan names, and do not report that camera as running.

**A camera or a Click that the builder does not name is not there.** Only numbers have defaults: a rate, a mode, a range. Take an open number from this page, write the file all the same, and say at the end what you took.

## 2. Write the file

This is a whole robot. An NXS Hub on `cam0` carries two NXS Pods, each with a camera and a Click. The cameras run in step, and everything goes into ROS 2.

```yaml
nxs: "1.4"
nodes:
  host: {type: jetson}
  ros2: {type: ros2}
  nxs-hub-cam0: {type: 'maxim,max96792a', parameters: {csi_lanes: 2, sync_source: fsync}}
  ser-cam0-a: {type: 'maxim,max96793'}
  nxs-pod-cam0-a: {type: nxs-pod, parameters: {alias: 0x32, door: 0x33}}
  camera-cam0-a: {type: 'framos,imx900', parameters: {mode: mode6_1920x1080_raw10}}
  click-nxs-pod-cam0-a: {type: iam20680, parameters: {sample_rate: 100}}
  enc-cam0-a: {type: encoder, parameters: {codec: jpeg}}
  ser-cam0-b: {type: 'maxim,max96793'}
  nxs-pod-cam0-b: {type: nxs-pod, parameters: {alias: 0x34, door: 0x35}}
  camera-cam0-b: {type: 'framos,imx900', parameters: {mode: mode6_1920x1080_raw10}}
  click-nxs-pod-cam0-b: {type: ms5611}
  enc-cam0-b: {type: encoder, parameters: {codec: jpeg}}
connections:
  nxs-hub-cam0.csi: [host.cam0]
  ser-cam0-a.gmsl: [nxs-hub-cam0.gmsl.A]
  nxs-pod-cam0-a.ser: [ser-cam0-a.csi]
  camera-cam0-a.csi: [nxs-pod-cam0-a.head]
  click-nxs-pod-cam0-a.mikrobus: [nxs-pod-cam0-a.mikrobus]
  nxs-pod-cam0-a.samples: [ros2.records]
  host.cam0.frames.A: [ros2.frames, enc-cam0-a.frames]
  enc-cam0-a.encoded: [ros2.frames]
  ser-cam0-b.gmsl: [nxs-hub-cam0.gmsl.B]
  nxs-pod-cam0-b.ser: [ser-cam0-b.csi]
  camera-cam0-b.csi: [nxs-pod-cam0-b.head]
  click-nxs-pod-cam0-b.mikrobus: [nxs-pod-cam0-b.mikrobus]
  nxs-pod-cam0-b.samples: [ros2.records]
  host.cam0.frames.B: [ros2.frames, enc-cam0-b.frames]
  enc-cam0-b.encoded: [ros2.frames]
  camera-cam0-a.gain: [camera-cam0-b.gain_in]
```

Copy it, then go through every row. Each part is one line, so you can delete by line. The rows name link B. Link A goes the same way.

| The robot has | Change |
|---|---|
| the NXS Hub on `cam1` | every `cam0` becomes `cam1` |
| a second NXS Hub | write all lines but `nxs`, `host` and `ros2` a second time with `cam1` for `cam0`. The aliases stay the same |
| nothing on link B | delete every line with `cam0-b` or `.B`, and `sync_source` |
| two NXS Pods and no camera at all | delete every line with `camera-`, `enc-` or `frames`, and `sync_source` |
| no Click named on NXS Pod B | delete the lines with `click-nxs-pod-cam0-b` or `nxs-pod-cam0-b.samples` |
| a camera with no NXS Pod on link B | delete every line with `nxs-pod-cam0-b` and the `gain` line, then add `camera-cam0-b.csi: [ser-cam0-b.csi]` |
| a monochrome IMX900 | add `chromacity: mono` to that camera's `parameters` |
| a Modalix | `host: {type: modalix}` |

Never change these: `alias` and `door` are `0x32` and `0x33` on link A, `0x34` and `0x35` on link B, on every NXS Hub. Every link in use has its `ser-` line. The `gain` line goes from A to B, once.

**One NXS Hub cannot mix.** If one link has a camera, the other has a camera too, or stays empty. An NXS Pod without a camera cannot run beside a camera. It goes on the second NXS Hub, or you leave it out and tell the builder.

**Rates.** Choose one of two ways for each NXS Hub:

- **In step**, only for two IMX900: keep `sync_source: fsync` and put the rate on the NXS Hub, `sync_fps: 25`. Without it the rate is 30. No camera has `fps`. Two NXS Hubs are not in step with each other.
- **Free**: delete `sync_source` and the `gain` line, and give every camera its own `fps: 30`. An IMX335 always runs free, and so does an IMX900 beside it.

Brightness is automatic, so write no `gain` and no `exposure` on the NXS Hub. Only if the builder asks for a fixed brightness, delete the `gain` line and put the values on the NXS Hub. In step that is `gain: 12` in dB, and the rate sets the exposure. For free cameras it is `gain: 12, exposure: 5000`, in dB and µs.

| Camera | `type`, `mode` | fps, one on an NXS Hub | fps, two on an NXS Hub |
|---|---|---|---|
| IMX900, 1920x1080 | `framos,imx900`, `mode6_1920x1080_raw10` | Jetson 20 to 150, Modalix 2 to 79 | Jetson 18 to 50, Modalix 2 to 39 |
| IMX900, 2064x1552 | `framos,imx900`, `allpixel_2064x1552_raw10` | Jetson 19 to 105 | Jetson 16 to 52 |
| IMX335, 1920x1080 | `framos,imx335`, `mode1_1920x1080_raw10` | Jetson 17 to 59, Modalix 2 to 44 | Jetson 15 to 43, Modalix 2 to 22 |

Two IMX900 at 60 need the NXS Hub on `cam1` of a Jetson, with `csi_lanes: 4`. It is 2 everywhere else. A Modalix takes 1920x1080 only.

**Clicks.** The `type` is the chip's name. Values are plain numbers in the unit shown, and no other value is taken:

| Click board | `type` | Measures | Parameters, the default first |
|---|---|---|---|
| 6DOF IMU 9 | `iam20680` | acceleration, rotation | `sample_rate` 100, 10, 25, 50, 200, 250, 500 Hz. `accel_fs` 8, 2, 4, 16 g. `gyro_fs` 2000, 250, 500, 1000 dps |
| 6DOF IMU 23 | `iim20670` | acceleration, rotation | `sample_rate` 100, 10, 25, 50, 200, 250 Hz. `accel_fs` 16, 2, 4, 32 g. `gyro_fs` 655, 41, 61, 82, 123, 164, 218, 246, 328, 437, 492, 874, 1311, 1966 dps |
| 6DOF IMU 3 | `fxos8700` | acceleration, magnetic field | `sample_rate` 100, 25, 50, 200, 400 Hz. `accel_fs` 4, 2, 8 g |
| 6DOF IMU 13 | `mc6470` | acceleration, magnetic field | `sample_rate` 64, 1, 2, 4, 8, 16, 32, 128, 256 Hz. `accel_fs` 8, 2, 4, 16 g |
| Altitude 6 | `ms5611` | air pressure, temperature | `sample_rate` 10, 1, 2, 5, 25 Hz |
| GNSS 7 | `neo_m9n` | GPS position | `rate` 1, 5, 10, 25 Hz |
| GNSS RTK | `zed_f9p` | GPS position to the centimetre | `rate` 1, 2, 5, 10 Hz |
| Magnetic Rotary 4 | `as5047d` | shaft angle | `sample_rate` 500, 10, 50, 100, 250, 1000 Hz |

For a value between two of these, take the next higher one and say so. Beside two cameras 100 is the safe rate for an IMU. A sensor that is not in this table does not run yet: leave it out and say so.

## 3. Bring it up

1. `nxs compose --dry-run` checks the file and changes nothing. The file is right when it exits 0 and prints no line that starts with `nodes.` or `/etc/aliensense/suite.yaml`. Such a line names the place and the fact, and the value to write stands under it.
2. `nxs compose` applies it. If it prints `reboot needed` (exit 3), run `sudo reboot`. After it, wait up to five minutes while `nxs describe` prints `is bringing the port up`. Until that line is gone, `OUT OF TUNE` and an NXS Pod that does not answer are no faults. Then run `nxs compose` again, which loads the Clicks.
3. If the robot has a Click, run `nxs up cam0` once after the last `nxs compose`, with the connector of its NXS Hub. The Click's topics start with that bring-up. The cameras on that NXS Hub stop until it ends.
4. `nxs describe` shows whether each link is up. `nxs compose` does not: it exits 0 with a dead cable too. The robot is up when `nxs describe` exits 0, its first line is `declaration: IN TUNE`, and each camera's line says `up`:

```
declaration: IN TUNE
cam0/A: framos,imx900 1920x1080 RAW10, up
cam0/B: framos,imx900 1920x1080 RAW10, up, errors 1
```

`errors 1` counts the faults of that link since the cameras came up, and it never falls. Run `nxs describe` again after a minute. A number that stands still needs no action. If it grows, tell the builder: take out every NXS Hub's supply, shut the host down, take out its supply, then check that cable. Then put the host's supply in first, and every NXS Hub's once the host has started.

`framos,imx900` in these lines is copied from your file. Also when all is up, nothing in them tells which camera is plugged in.

ROS 2 then has `/nxs/cam0/A/image_raw`, `/nxs/cam0/A/image_raw/compressed` and the Click's topics beside them, such as `/nxs/cam0/A/imu`.

To see whether a Click delivers, run `nxs nxs-pod-cam0-a run view --count 3` with the name of its NXS Pod. It prints three readings with their units and ends in `Stopped after 3 samples`. A silent Click ends in `Stopped after 0 samples` after 15 seconds, and the command exits 0 then too. Section 4 says what to do about it. The `lost` in that line is no fault of the robot. It counts this short look alone, so leave it out of your report.

To see that a Click's topic arrives, count it for 15 seconds:

```sh
source /opt/ros/jazzy/setup.bash
export FASTDDS_BUILTIN_TRANSPORTS=UDPv4
timeout -s INT 15 ros2 topic hz /nxs/cam0/A/imu
```

```
…
average rate: 100.934
	min: 0.000s max: 0.163s std dev: 0.01423s window: 1015
…
```

The topic arrives if `average rate` lines come, near the Click's rate. The warning `does not appear to be published yet` can stand before them. If no such line comes in the 15 seconds, run step 3 once more and count again. If it stays so, tell the builder. The count ends with exit 124 either way.

`ros2 topic list | grep nxs` names the topics to count. Its first call can show some of them or none, since ROS 2 is still finding them, so run it twice. It also lists a topic that a program only listens to, so the list alone does not show that data arrives. On a Modalix leave out the first line of the block, since its login shell has ROS 2 already.

## 4. When it is not so

With a dead cable on link B, `nxs compose` says `cam0: degraded` and `cam0/B: nothing answers on link B …: the port comes up without it`, and `nxs describe` exits 1:

```
declaration: OUT OF TUNE (1 finding(s))
  ! nodes.nxs-pod-cam0-b: nxs-pod-cam0-b does not answer on i2c /dev/i2c-cam0@0x34
cam0/A: framos,imx900, up
cam0/B: down, joining when the link locks
```

The file is right, so leave link B in it. Link A runs on, and `nxs down` would stop it too, so do not look further.

Tell the builder: take out every NXS Hub's supply, shut the host down, take out its supply, then check that cable and that NXS Pod. A supply that is switched off but still plugged in counts as connected, and it can destroy the host's camera inputs. Afterwards the host gets its supply first, and each NXS Hub once the host has started.

Give these steps every time you send somebody to a cable, an NXS Pod or a camera, whatever the reason. Only a Click needs less, as the table says.

| Line | Do |
|---|---|
| `… need nxsd: sudo systemctl start nxsd` | run that command |
| `… is not offered: …` or `… is outside …` | write a value the line names |
| `fps is not declared: under frame sync …` | delete `fps` from the cameras |
| `the Click in the NXS Pod's socket … fails the probe` | another Click is plugged in than the file says: ask the builder which |
| `Stopped after 0 samples` | that sensor does not run, although `nxs describe` says `IN TUNE`. Tell the builder: take out every NXS Hub's supply, push the Click down until it sits flat, give the supply back. The host stays on, and nobody touches a cable. Then look again |
| `cam0: the NXS Hub does not answer` | ask the builder whether that NXS Hub has power. If it has: take out every NXS Hub's supply, shut the host down, take out its supply, then check the flat cable. Then put the host's supply in first, and every NXS Hub's once the host has started |
| `cam0/A: 60 fps asked, 58 delivered` | write a lower rate, then `nxs compose` |
| `cam0: the bring-up stopped`, any other reason | run `nxs up cam0` once. If it stops again, give the builder the lines before it |

No fault are `not read. A compose puts …` and `jpeg composes on the CPU row …` in a dry run, `link B reads not locked and is not in the declaration` for a cable you do not use, `generation 1 stands`, and `OUT OF TUNE` before the first compose.

At the end, tell the builder:

- what runs, at which rate, and what is down
- every default you took
- that you cannot see which kind of camera is plugged in, so they look at each camera themselves. If the scan of section 1 named another kind than they did, name both
