# gainpair: one gain on a synced pair, read on both heads

A frame-synced pair runs one gain: the leading link's capture session decides
it, and the executor's tick in `nxsd` copies it to the following head along
the image's value connection, `gain` into `gain_in`, once a tick (0.5 s)
when the two differ. `gainpair` reads both heads' analog gain registers once a
frame at the port's rate and says how closely the following head keeps up. It
is a bench tool: no command calls it, and the wheel does not carry it.

It samples what the tick copies: the heads and the gain register of the
pack's `build_follow` for the port, the leader and the follower the port
record names, or the port's first two camera links on a pair a declared
gain locks. `--leader`, `--follower` and `--reg` replace the
addresses and the register; `--bus` replaces the port's bus. Each sample takes
the bus lock every tool run shares in one attempt, so a frame another run holds
the bus in is skipped, and the tool writes nothing.

Copy `gainpair.py` to the host and run it with the interpreter the installed
`nxs` runs on, while a capture keeps both heads streaming:

```sh
nxs host run view cam0 &
"$(dirname "$(readlink -f "$(command -v nxs)")")/python" gainpair.py cam0 --seconds 60
```

It prints what it samples, a line whenever either head's gain changes, and
the summary:

```
sampling cam0: A at 0x1e, B at 0x1b, gain register 0x3514, 30 fps for 60 s
t=0.000 A=21.4dB B=21.4dB
t=7.233 A=22.9dB B=21.4dB
t=7.267 A=22.9dB B=22.9dB
...
summary: 1798 samples, 2 skipped, A changed 24 times, B behind within the tick 22 times, out of step 0 samples (longest 0.0 ms, max 0.0 dB)
```

A sample is skipped while another run holds the bus, or when the leader's gain
changed and two reads of it disagree, since its driver writes the bytes under
its own hold.

A sample finds B at A's gain, or at a gain A held within the last tick's
frames (15 at 30 fps). Both are in step, and the summary counts the second as
`B behind within the tick`. The tick copies A's gain once a tick. While A's
loop converges and moves its gain every frame, B holds the last tick's gain
for up to a tick. A sample in which B holds none of those gains is out of step.

The summary counts the out-of-step samples and the widest gap among them in
dB. It also names the longest stretch of them, from its first sample to the
first in-step one or to the end of the run. A sample right after a skipped
slot that differs from its leader is not judged: the leader's gain of the
missing frame is unknown. A slot is skipped while another run holds the bus or two
reads of the leader disagree. The summary counts those samples apart as
`after skipped slots not judged`.

On a matched pair no out-of-step stretch
lasts longer than one tick and one frame period. That is 533 ms at 30 fps, and
the sampler adds a few milliseconds of jitter.

B's capture session starts locked at 0 dB, and the kernel driver writes that
gain to B's head as the session starts. B holds it until the next tick copies
A's gain: one out-of-step stretch, a tick long at most.

Under a declared gain neither head moves, and the summary reads
`A changed 0 times, B behind within the tick 0 times, out of step 0 samples (longest 0.0 ms, max 0.0 dB)`.
