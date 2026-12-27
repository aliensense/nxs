"""A pod's `view` program, `nxs <pod> run view`: the sample table, its rate meter, and the egress decimation a target rate asks for."""

import collections
import os
import sys
import time
from typing import Optional

from nxs.personality.capabilities import configure_stream
from nxs.personality.client import SupportsCalibration
from nxs.personality.description_pod import running_click, whole_name
from nxs.personality.click_facts import (
    effective_scale_fields, is_decodable, parse_sample, sample_width)
from nxs.term import status_line


class _RateMeter:
    """The sample rate by the pod's clock, read from each sample's
    timestamp (the host's arrival clock for a transport that stamps none):
    over a rolling one-second window for a row, over the whole read for the
    closing line. A timestamp that runs backward, as after a pod restart,
    starts both again."""

    def __init__(self, window_us: int = 1_000_000):
        self._window_us = window_us
        self._stamps: collections.deque = collections.deque()
        self._first: Optional[int] = None
        self._count = 0

    def tick(self, stamp_us: int) -> Optional[float]:
        """Record one sample's timestamp and return the rate over the window
        in Hz, None until two samples span some time."""
        if self._stamps and stamp_us < self._stamps[-1]:
            self._stamps.clear()
            self._first, self._count = None, 0
        if self._first is None:
            self._first = stamp_us
        self._count += 1
        self._stamps.append(stamp_us)
        while stamp_us - self._stamps[0] > self._window_us:
            self._stamps.popleft()
        return _rate(len(self._stamps), stamp_us - self._stamps[0])

    def average(self) -> Optional[float]:
        """The rate over the whole read in Hz, None below two samples."""
        if self._first is None:
            return None
        return _rate(self._count, self._stamps[-1] - self._first)


def _rate(count: int, span_us: int) -> Optional[float]:
    """`count` samples whose first and last lie `span_us` apart, in Hz."""
    return (count - 1) * 1e6 / span_us if count > 1 and span_us > 0 else None


def _duration(seconds: float) -> str:
    """A read's length as the closing line prints it: ms below a second."""
    return f"{seconds:.1f}s" if seconds >= 1 else f"{seconds * 1000:.0f}ms"

# Human display units for the stream table, keyed by a field's declared
# canonical pod. Render-time only: the wire and every machine consumer stay SI.
DISPLAY_UNITS = {
    'kelvin': ('°C', lambda v: v - 273.15),
}

def _display_unit(unit, human):
    """The unit label the stream header shows for `unit`."""
    if human and unit in DISPLAY_UNITS:
        return DISPLAY_UNITS[unit][0]
    return unit

def _display_value(v, unit, human):
    """`v` converted to its display unit; strings and SI mode pass through."""
    if human and not isinstance(v, str) and unit in DISPLAY_UNITS:
        return DISPLAY_UNITS[unit][1](v)
    return v

def _format_sample_columns(values, output_fields, human=False):
    """Format a parsed sample's fields into one line: decoded text with trailing
    CR/LF stripped, numbers at a fixed `10.4g`. `human` applies `DISPLAY_UNITS`."""
    parts = []
    for f in output_fields:
        v = _display_value(values.get(f['name'], 0), f.get('unit', ''), human)
        if isinstance(v, str):
            parts.append(v.rstrip('\r\n'))
        else:
            parts.append(f"{v:10.4g}")
    return '  '.join(parts)

def _looks_textual(data: bytes) -> bool:
    """True if every byte is printable ASCII or tab/CR/LF, so text-shaped
    payloads (NMEA, AT lines) render readably; binary falls back to hex."""
    return all(b in (0x09, 0x0A, 0x0D) or 0x20 <= b <= 0x7E for b in data)

#: How often the `-q` status line is drawn again.
QUIET_WINDOW_S = 0.5
#: A finite read gives up after this long with no sample, so it ends
#: through its own no-data path well inside any caller's timeout.
STREAM_SILENCE_S = 15.0
#: Width of the per-row `[ rate Hz] n=... ts=...` prefix, shared with the
#: header pad: fits `[9999.0 Hz] n=65535` plus a 12-digit microsecond timestamp.
PREFIX_W = 36


class _QuietLine:
    """The `-q` status line of a read, drawn once a window: the rate over
    the window, the sensor's rate by the seqs it counted, the average, the
    samples the sensor made that the host did not take, the stream's lost
    count and the VM restarts. A VM restart (a slot reload after an error)
    resets the seq counter mid-stream, and the stats start again across it."""

    def __init__(self, start: float):
        self._prev_seq: Optional[int] = None
        self._first_seq: Optional[int] = None
        self._window_seq0: Optional[int] = None
        self._restarts = 0
        self._window_start = start
        self._window_samples = 0
        self._next_print = start + QUIET_WINDOW_S

    def take(self, seq: int, now: float, samples: int, meter: _RateMeter, t) -> None:
        """Count the sample of seq `seq`, the read's `samples`th, at `now`."""
        self._restarted(seq, now)
        self._shown(seq, now, samples, meter, t)

    def _restarted(self, seq: int, now: float) -> None:
        """Start the stats again where `seq` reads as a VM restart."""
        if _looks_like_vm_restart(self._prev_seq, seq):
            self._restarts += 1
            self._first_seq = self._window_seq0 = seq
            self._window_samples, self._window_start = 0, now
            print(f"\n(VM restart #{self._restarts} detected — stats reset)")
        self._prev_seq = seq
        if self._first_seq is None:
            self._first_seq = seq

    def _shown(self, seq: int, now: float, samples: int, meter: _RateMeter, t) -> None:
        """Draw the status line once its window has passed."""
        if self._window_seq0 is None:
            self._window_seq0 = seq
        self._window_samples += 1
        if now < self._next_print:
            return
        win_dt = now - self._window_start
        inst = self._window_samples / win_dt if win_dt > 0 else 0
        sensor_rate = ((seq - self._window_seq0) & 0xFFFF) / win_dt \
            if win_dt > 0 else 0
        avg = meter.average() or 0.0
        # Sensor produced this many more than received. Under host
        # pacing (I2C poll, --hz decimation) most is skip, not loss.
        skipped = max(0, ((seq - self._first_seq) & 0xFFFF) - samples + 1)
        lost = "" if t.lost_samples is None else f"  lost={t.lost_samples:4d}"
        status_line(f"rx={samples:6d}  rate={inst:6.1f} Hz  "
                    f"sensor={sensor_rate:6.1f} Hz  avg={avg:6.1f} Hz  "
                    f"skipped={skipped:4d}{lost}  restarts={self._restarts:2d}")
        self._window_start, self._window_samples, self._window_seq0 = now, 0, seq
        self._next_print = now + QUIET_WINDOW_S


class _Rows:
    """What a read shows of each sample by the command's form: a record of
    the JSON document, the `-q` status line, or a row; then its end, the
    document or the closing line."""

    def __init__(self, t, args, fields, local_fields, cal_record, name: str, human: bool, as_json: bool):
        self._t = t
        self._args = args
        self._fields = fields
        self._local_fields = local_fields
        self._cal_record = cal_record
        self._name = name
        self._human = human
        self._as_json = as_json
        self._count = args.count
        self._samples = 0
        # The stream's count of lost samples, read while it stands: the read's
        # end closes the stream, and a closed stream counts none.
        self._lost = None
        self._records: list = []
        self._meter = _RateMeter()
        self._quiet = _QuietLine(time.time()) if args.quiet else None

    def take(self, s) -> bool:
        """Show the sample `s`: whether the read took the count it asked."""
        now = time.time()
        self._samples += 1
        self._lost = self._t.lost_samples
        rolling = self._meter.tick(s.timestamp_us if s.timestamp_us is not None
                                   else int(now * 1e6))
        if self._as_json:
            self._records.append(_record(s, self._values(s)))
        elif self._quiet is not None:
            self._quiet.take(s.count, now, self._samples, self._meter, self._t)
        else:
            self._row(s, rolling)
        return self._count is not None and self._samples >= self._count

    def end(self, personality_name: str) -> int:
        """The read's end: the JSON document, 1 where it holds no sample, else
        the closing line and 0."""
        avg = self._meter.average()
        if self._as_json:
            return _document(personality_name, self._fields, self._records, avg)
        print(_closing_line(self._samples, avg, self._lost))
        return 0

    def _row(self, s, rolling: Optional[float]) -> None:
        """The row of `s`: its bytes with `--raw`, its text or bytes where no
        field decodes it, else its values under the fields."""
        ts = f" ts={s.timestamp_us}" if s.timestamp_us is not None else ""
        rate = f"{rolling:6.1f}" if rolling is not None else f"{'-':>6}"
        prefix = f"[{rate} Hz] n={s.count:5d}{ts}"
        if self._args.raw:
            print(f"{prefix}  {' '.join(f'{b:02X}' for b in s.raw)}")
        elif not self._fields:
            print(_undecoded(prefix, s.raw))
        else:
            print(f"{prefix:<{PREFIX_W}s}  "
                  f"{_format_sample_columns(self._values(s), self._fields, self._human)}")

    def _values(self, s):
        """The decoded values of `s`: the device's, else the local personality's decode of its bytes."""
        return s.values or (parse_sample(s.raw, self._local_fields, self._cal_record, self._name)
                            if self._local_fields else {})


def cmd_stream(t, args):
    """Stream samples over any transport, rendering the decoded `Sample`s from
    iter_samples() the same way whatever the transport."""
    name = _running_name(t)
    personality_name = name or args.personality
    if not personality_name:
        return _none_named(t, args)
    sample_size = t.read_sample_size()
    every_nth = configure_stream(t, args.hz)
    fields, local_fields = _stream_fields(t, name, args, sample_size)
    # A JSON document is finite and decoded: --count samples (5 when omitted)
    # in SI, the fields named with their units, nothing else on stdout.
    as_json = getattr(args, 'json', False)
    if as_json and (refused := _json_refused(args, fields)) is not None:
        return refused
    human = args.units != 'si' and not as_json
    _print_header(personality_name, fields, sample_size, every_nth, args, as_json, human)
    valued = as_json or not (args.raw or args.quiet)
    # Only the decode of this host's own reads the record here: the client's stream reads its own.
    cal_record = _calibration(t) if local_fields and valued else None
    rows = _Rows(t, args, fields, local_fields, cal_record, name, human, as_json)
    _read(t, args, every_nth, rows, valued)

    return rows.end(personality_name)


def _none_named(t, args) -> int:
    """The refusal of a view that knows no personality's name, exit 1. A pod
    that runs none says so. The I²C map names a stored image alone, and no
    read serves the checksum of an image loaded into RAM, so one whose name
    this host keeps no record of is named by the caller with `-p`."""
    from nxs.personality.pod_cli import _target_flags
    from nxs.personality.status import RAM_IMAGE, running_personality

    if running_personality(t) != RAM_IMAGE:
        print("No personality loaded.")
        return 1
    print(f"the NXS Pod runs {RAM_IMAGE} whose name this host keeps no record of\n"
          f"  - nxs {_target_flags(args)} run view -p <personality>", file=sys.stderr)
    return 1


def _running_name(t) -> str:
    """The personality the device names. The name's first
    GetDriverInfo transfer can drop on a fresh link; retry so a flaky
    round-trip doesn't refuse a running device."""
    name = ""
    for attempt in range(3):
        name = whole_name(t)
        if name:
            break
        if attempt < 2:
            time.sleep(0.2)
    return name


def _calibration(t):
    """The device's calibration record, None where it serves none. A read that fails ends the view: values
    without their calibration would look like any other."""
    return t.read_calibration() if isinstance(t, SupportsCalibration) else None


def _stream_fields(t, name: str, args, sample_size: int):
    """`(fields, local fields)`: the device's own output descriptors, and a
    local-compiled set for the column header and as a fallback when the
    device serves none. A field type this nxs cannot decode streams raw
    bytes, and a size the descriptors do not fit is warned."""
    device_fields = t.read_outputs()
    local_fields = [] if device_fields else (_get_output_fields(t) if name
                                             else _get_output_fields_by_name(args.personality))
    fields = device_fields or local_fields
    if fields and not is_decodable(fields):
        print("warning: the personality declares an output type this nxs "
              "version can't decode; streaming raw bytes — update nxs",
              file=sys.stderr)
        fields = []
    if fields:
        _warn_width(fields, sample_size, bool(device_fields))
    return fields, local_fields


def _warn_width(fields, sample_size: int, from_device: bool) -> None:
    """Warn where the descriptors' width does not fit the device's
    SAMPLE_SIZE. `sample_width()` is a lower bound: only overflowing fields
    fail to decode. A string field's count is a ceiling, so a larger size is
    inconsistent."""
    derived = sample_width(fields)
    has_string = any(f.get('type') == 'string' for f in fields)
    mismatch = derived is not None and (
            (sample_size > derived) if has_string else (derived > sample_size))
    if mismatch:
        cause = ("on-device descriptors are inconsistent — firmware bug, "
                 "corruption, or an unsupported proto version"
                 if from_device else
                 "the local personality file looks stale or wrong for this image")
        print(f"warning: output descriptors sum to {derived} B/sample "
              f"but the device reports SAMPLE_SIZE={sample_size}; "
              f"decoded values may be wrong ({cause})", file=sys.stderr)


def _json_refused(args, fields) -> Optional[int]:
    """1 for a JSON read of no output descriptors or of a count below 1,
    said; None once `args.count` holds the count, 5 where none is given."""
    if not fields:
        print("nxs run view --json: the personality serves no output descriptors "
              "to decode", file=sys.stderr)
        return 1
    if args.count is None:
        args.count = 5
    elif args.count < 1:
        # A finite document of nothing is not a document.
        print(f"nxs run view --json: count is at least 1, not {args.count}",
              file=sys.stderr)
        return 1
    return None


def _print_header(personality_name: str, fields, sample_size: int, every_nth: int, args, as_json: bool,
                  human: bool) -> None:
    """The read's head: the columns and their units where the rows show
    fields, else the one line that names the stream. A JSON read has none."""
    if as_json:
        return
    if fields and not args.raw and not args.quiet:
        header = "  ".join(f"{f['name']:>10s}" for f in fields)
        pods = "  ".join(
            f"{'(' + _display_unit(f.get('unit', ''), human) + ')':>10s}"
            for f in fields)
        print(f"Streaming {personality_name} — {len(fields)} fields, "
              f"{sample_size}B/sample, every_nth={every_nth} (ctrl-C to stop)\n")
        print(f"{'':>{PREFIX_W}s}  {header}")
        print(f"{'':>{PREFIX_W}s}  {pods}")
    else:
        print(f"Streaming {personality_name} (sample_size={sample_size}, "
              f"every_nth={every_nth}, ctrl-C to stop)\n")


def _read(t, args, every_nth: int, rows: _Rows, valued: bool) -> None:
    """Each sample of the stream handed to `rows`, with its calibration where
    `rows` shows its values (`valued`), until it took its count or
    ctrl-C, the stream stopped after. A finite read gets a silence deadline:
    without one a muted sensor holds the loop until an outer timeout kills
    the process, skipping the `finally`."""
    silence = STREAM_SILENCE_S if args.count is not None else None
    try:
        t.start_stream(every_nth)
        for s in t.iter_samples(timeout=1.0, calibrated=valued, max_silence_s=silence):
            if rows.take(s):
                break
    except KeyboardInterrupt:
        pass
    finally:
        if args.quiet:
            print()
        try:
            t.stop_stream()
        except Exception:
            pass


def _undecoded(prefix: str, raw: bytes) -> str:
    """The row of a sample no field decodes: its text where it reads as text, else its bytes."""
    if _looks_textual(raw):
        return f"{prefix} len={len(raw)}  {raw.decode('ascii').rstrip(chr(13) + chr(10))}"
    return f"{prefix} len={len(raw)}  {' '.join(f'{b:02X}' for b in raw)}"


def _record(s, values) -> dict:
    """The JSON document's record of `s`, its numbers as floats."""
    return {"n": int(s.count), "ts_us": s.timestamp_us,
            "values": {k: (float(v) if isinstance(v, (int, float))
                           and not isinstance(v, bool) else v)
                       for k, v in values.items()}}


def _document(personality_name: str, fields, records: list, avg: Optional[float]) -> int:
    """Print the JSON document of the read: 0 where it holds a sample, else 1."""
    import json

    from nxs.schemas import RELEASE
    doc = {
        "nxs": RELEASE,
        "personality": personality_name,
        "fields": [{"name": f["name"], "unit": f.get("unit", "")} for f in fields],
        "samples": records,
    }
    if avg is not None:
        doc["rate_hz"] = round(avg, 3)
    print(json.dumps(doc, indent=2))
    return 0 if records else 1


def _closing_line(samples: int, avg: Optional[float], lost: Optional[int]) -> str:
    """The line a read ends on: the samples taken, how long they took and
    the rate, and the samples the stream lost."""
    detail = [f"{avg:.1f} Hz avg"] if avg is not None else []
    if lost:
        detail.append(f"{lost} lost")
    span = f" in {_duration(samples / avg)}" if avg else ""
    tail = f" ({', '.join(detail)})" if detail else ""
    return f"\nStopped after {samples} samples{span}{tail}"


def _looks_like_vm_restart(prev_seq, curr_seq, threshold: int = 1000) -> bool:
    """Whether the sample seq jumped backwards (a VM restart): the u16 counter
    wraps with a masked delta of 1, so a reset reads as a near-65535 delta."""
    if prev_seq is None:
        return False
    raw_delta = (curr_seq - prev_seq) & 0xFFFF
    return raw_delta > threshold

def _click_class(personality_name):
    """The click personality class the device names: by its name among the
    installed ones (lower-cased), else by its class name; None when nothing
    installed carries it."""
    from nxs.discovery import ClickPersonalityNotFound, known_click_personalities, load_click_personality
    try:
        return load_click_personality(personality_name.lower())
    except ClickPersonalityNotFound:
        pass
    for name in known_click_personalities():
        try:
            cls = load_click_personality(name)
        except ClickPersonalityNotFound:
            continue
        if cls.__name__ == personality_name:
            return cls
    return None

def _get_output_fields_by_name(personality_name, config=None):
    """Compile the named click personality locally with the given config
    for field descriptors; [] if the name does not resolve or the compile
    fails."""
    cls = _click_class(personality_name)
    if cls is None:
        return []
    try:
        compiled = cls().compile(config or {})
        # Fold the live parameter scaling in, matching what the device serves.
        return effective_scale_fields(compiled.output_fields, compiled.params)
    except Exception as e:
        print(f"(warning: could not load output fields: {e})", file=sys.stderr)
        return []

def warn_parameters_unread(error: Exception) -> None:
    """The one line of a live parameter read that failed: no output is
    decoded at the compiled defaults in its place."""
    print(f"warning: could not read live parameters ({error}) — refusing to "
          f"decode with compiled defaults, which would print plausible "
          f"but wrong values", file=sys.stderr)

def _get_output_fields(t):
    """Get output field descriptors by compiling the click personality
    the device runs locally, with the device's current parameter values so
    scales match its configuration."""
    cls = _click_class(running_click(t) or "")
    if cls is None:
        return []

    # Read the device's parameter values to build a matching config; a field whose
    # scale tracks a parameter would otherwise decode at the compiled default.
    config = {}
    try:
        caps = t.read_capabilities()
        for p in caps:
            config[p['name']] = p['current']
    except Exception as e:
        warn_parameters_unread(e)
        return []

    # Compile with current config to get output fields with correct scales
    try:
        compiled = cls().compile(config)
        # Fold the live parameter scaling in, matching what the device serves.
        return effective_scale_fields(compiled.output_fields, compiled.params)
    except Exception as e:
        print(f"(warning: could not load output fields: {e})", file=sys.stderr)
        return []


def add_stream_parser(sub) -> None:
    """The arguments of a pod's `view` program."""
    p_stream = sub.add_parser('view', help='Stream sensor data')
    p_stream.add_argument('-n', '--count', type=int, default=None,
                          help='Number of samples (default: infinite)')
    p_stream.add_argument('--raw', action='store_true',
                          help='Show raw hex bytes')
    p_stream.add_argument('--hz', type=int, default=None,
                          help='Target output rate in Hz (no cap). I2C: host '
                               'polls the window at this rate, reading the '
                               'latest sample (size it to your bus). Cyphal: '
                               'the device streams; --hz sets the sample rate '
                               'where a sample_rate parameter exists. Default when '
                               'omitted: the personality\'s sample_rate, else '
                               '~100 Hz on I2C.')
    p_stream.add_argument('-p', '--personality', default=None,
                          help='Click personality name (e.g. iam20680), used to '
                               'fetch scale/unit metadata so the stream prints '
                               'named fields instead of hex. Ignored where the '
                               'device serves its own descriptors (I2C, '
                               'Cyphal).')
    p_stream.add_argument('-q', '--quiet', action='store_true',
                          help="Don't print each sample; print a rolling "
                               "rate summary ~once per second. Use this to "
                               "measure peak wire-level throughput without "
                               "terminal rendering overhead.")
    p_stream.add_argument('--json', action='store_true',
                          help='One JSON document naming its release: the fields '
                               'with their units and --count decoded samples '
                               '(5 when --count is omitted). The MCP '
                               'server\'s `run` of `view --json` returns it.')
    p_stream.add_argument('--units', choices=['human', 'si'],
                          default=os.environ.get('NXS_UNITS',
                                                 'human').strip().lower(),
                          help='Display units for the sample table: human '
                               'converts kelvin to °C (header follows); si '
                               'prints the canonical SI values verbatim. '
                               'Display-only — the device always publishes '
                               'SI. Default: $NXS_UNITS, else human.')
