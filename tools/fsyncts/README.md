# fsyncts: the frame-sync proof by hardware timestamps

The tool runs one libargus capture session over two capture ids. Per frame, the
capture metadata carries both sensors' start-of-frame stamps on the Tegra TSC
(`Ext::ISensorTimestampTsc`). `getSensorSofTimestampTsc` reads the first device
of the session, and `getSensorSofTimestampTsc2` the second. Their difference is
the sensor-side skew, independent of delivery. The buffer PTS a GStreamer
consumer sees are delivery times with millisecond scheduling jitter, so they
cannot judge sync.

Build on the Jetson against the multimedia API headers (the package
`nvidia-l4t-jetson-multimedia-api` at the booted L4T build, installed or
unpacked with `dpkg-deb -x`):

```sh
g++ -std=c++11 -O2 -I "$MMAPI/argus/include" fsyncts.cpp \
    -L/usr/lib/aarch64-linux-gnu/nvidia -lnvargus_socketclient -lEGL -lpthread -o fsyncts
```

Run with the tool's choreography, consumer first and the CSI gate second, on a
port that `nxs up <port>` and `nxs <nxs_hub> set sync_source=fsync` brought up (stop
the viewers first):

```sh
./fsyncts <idA> <idB> <mode index> <frames> [exposure_us] [fps] > sof.tsv
```

The columns are the frame counter, both frame numbers, both stamps as seen from
each stream's metadata and both end-of-frame stamps, in nanoseconds. On the
bench, a 1920x1080 pair at 70 fps under the NXS Hub's generator showed a skew of
−5..+5 µs over 200 frames (2026-09-16). The frame period was 14.2852 ms with
3 µs standard deviation on both heads.
