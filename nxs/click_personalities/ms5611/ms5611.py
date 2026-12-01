"""
MS5611 personality for NXS VM.

TE Connectivity MS5611-01BA03 barometer; datasheet ENG_DS_MS5611-01BA03_B3.
Bus: I2C command protocol at 0x76/0x77 (CSB strap): RESET, CONVERT D1/D2, ADC READ, PROM READ.
Config: osr 256|512|1024|2048|4096 (4096), compile-time, the ratio's CONVERT opcodes and wait;
    sample_rate 1|2|5|10|25 Hz (10), poll cadence.
Outputs: pressure (Pa), temperature (K), compensated on-device (first and second order).
Pins: none (no data-ready or reset pin; RESET is command 0x1E).
"""

from nxs.sensor import CompileError, I2cCommandClickPersonality, Sample


class Ms5611(I2cCommandClickPersonality):
    """MS5611 barometer, I2C command protocol with on-device int64 compensation."""

    PINS = {}                       # command/convert-paced; no DRDY line
    I2C_ADDRS = [0x76, 0x77]        # CSB strap selects the address LSB
    WHO_AM_I_REG = 0x00
    WHO_AM_I_VALUES = []            # no identity register on this part
    # The RESET acknowledge alone: the part has no readable identity.
    PROBE_STRENGTH = "presence"
    WHO_AM_I_SKIP_REASON = (
        "MS5611 has no WHO_AM_I / identity register; it is a command-"
        "protocol part whose presence is established by RESET reloading "
        "the PROM and the coefficient reads in configure()."
    )

    # ---- Command set (datasheet, Commands section) ----------------
    CMD_RESET = 0x1E                # reloads the calibration PROM into the chip
    PROM_C1 = 0xA2                  # C1..C6 at 0xA2,0xA4,0xA6,0xA8,0xAA,0xAC (16-bit BE)
    CMD_CONVERT_D1 = 0x40           # convert D1 (pressure) at OSR 256
    CMD_CONVERT_D2 = 0x50           # convert D2 (temperature) at OSR 256
    # ADC READ = 0x00 (24-bit). Per OSR: the step added to both CONVERT
    # opcodes, and the max conversion time rounded up to whole ms.
    OSR_CONVERSIONS = {
        256: (0x0, 1),              # max conversion 0.60 ms
        512: (0x2, 2),              # max conversion 1.17 ms
        1024: (0x4, 3),             # max conversion 2.28 ms
        2048: (0x6, 5),             # max conversion 4.54 ms
        4096: (0x8, 10),            # max conversion 9.04 ms
    }
    OSR_DEFAULT = 4096

    def probe(self):
        # RESET reloads the factory PROM; datasheet reload time 2.8 ms.
        self.send_command(self.CMD_RESET)
        self.sleep_ms(3)

    def select_osr(self, config):
        """Take the conversion of the ratio `config` names, 4096 when it
        names none (and stamp that into `config`)."""
        osr = config.setdefault('osr', self.OSR_DEFAULT)
        for ratio, conversion in self.OSR_CONVERSIONS.items():
            if ratio == osr:
                self._conversion = conversion
                return
        raise CompileError(
            f"config osr={osr!r} matches no measure variant; "
            f"declared values: {sorted(map(str, self.OSR_CONVERSIONS))}.")

    def convert(self, cmd):
        """Send CONVERT `cmd` at the selected ratio and wait its conversion."""
        step, wait_ms = self._conversion
        self.send_command(cmd + step)
        self.sleep_ms(wait_ms)

    def configure(self, config):
        # The CONVERT opcodes differ per ratio, so osr has no patch site and
        # is a compile-time key, taken before the parameters.
        self.select_osr(config)
        # No rate register: sample_rate patches the poll interval. At OSR 4096 a
        # full convert+read cycle is ~20 ms, so the ladder stops at 25 Hz.
        self.declare_parameters_from_facts()

        # Factory PROM coefficients (16-bit big-endian), read once and bound to
        # self so they persist into measure().
        self.c1 = self.read(self.PROM_C1 + 0, 2)   # SENS_T1   pressure sensitivity
        self.c2 = self.read(self.PROM_C1 + 2, 2)   # OFF_T1    pressure offset
        self.c3 = self.read(self.PROM_C1 + 4, 2)   # TCS       temp. coeff. of sensitivity
        self.c4 = self.read(self.PROM_C1 + 6, 2)   # TCO       temp. coeff. of offset
        self.c5 = self.read(self.PROM_C1 + 8, 2)   # T_REF     reference temperature
        self.c6 = self.read(self.PROM_C1 + 10, 2)  # TEMPSENS  temperature sensitivity

        # Polynomial output: P in Pa (100009 -> 100009 Pa, scale 1.0 -> pascal);
        # TEMP in centi-degC (2007 -> 20.07 C, scale 0.01 + 273.15 -> kelvin).
        self.set_output([
            {'name': 'pressure',    'type': 'int32', 'byte_order': 'big',
             'scale': 1.0},
            {'name': 'temperature', 'type': 'int32', 'byte_order': 'big',
             'scale': 0.01, 'offset': 273.15},
        ])
        self.set_sample_size(8)     # two int32 fields

    # ---- Measure loop ------------------------------------------------
    # CONVERT D2 then D1 at the configured ratio, read the 24-bit ADC after
    # each, and run the datasheet's compensation on-device (int64).

    @I2cCommandClickPersonality.measure_loop(trigger="poll", sample_rate=10)
    def measure(self):
        self.convert(self.CMD_CONVERT_D2)   # temperature
        d2 = self.read(0x00, 3)             # 24-bit temperature ADC
        self.convert(self.CMD_CONVERT_D1)   # pressure
        d1 = self.read(0x00, 3)             # 24-bit pressure ADC
        # First-order compensation (datasheet).
        dt   = d2 - self.c5 * 2**8
        temp = 2000 + dt * self.c6 // 2**23
        off  = self.c2 * 2**16 + self.c4 * dt // 2**7
        sens = self.c1 * 2**15 + self.c3 * dt // 2**8

        # Second-order temperature compensation (datasheet).
        if temp < 2000:
            t2    = dt * dt // 2**31
            f     = (temp - 2000) * (temp - 2000)
            off2  = 5 * f // 2
            sens2 = 5 * f // 4
            if temp < -1500:
                g     = (temp + 1500) * (temp + 1500)
                off2  = off2 + 7 * g
                sens2 = sens2 + 11 * g // 2
            temp = temp - t2
            off  = off - off2
            sens = sens - sens2

        p = (d1 * sens // 2**21 - off) // 2**15
        return Sample(pressure=p, temperature=temp)
