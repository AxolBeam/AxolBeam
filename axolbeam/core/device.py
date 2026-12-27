""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields

ORDER_KEYS = ("layer", "group", "priority")
ORDER_LABELS = {"layer": "Order by Layer", "group": "Order by Group", "priority": "Order by Priority"}


@dataclass
class OptimizeSettings:
    enabled: bool = True                     # "Enable Optimization and output re-ordering"
    orders: list = field(default_factory=lambda: ["layer", "priority"])
    inner_first: bool = True
    by_direction: bool = False
    direction: str = "top"
    reduce_travel: bool = True
    hide_backlash: bool = False
    reduce_direction_changes: bool = False
    best_start: bool = False
    corners: bool = False
    best_direction: bool = True
    remove_overlaps: bool = False
    overlap_distance: float = 0.025          # mm


AIR_COMMANDS = ("M7", "M8", "none")      # the first one is the default


@dataclass
class DeviceProfile:
    name: str = "Mein Laser"
    # ---- Dimensions / Units
    width: float = 443.0
    height: float = 397.0
    cnc_machine: bool = False
    machine_coords: bool = False
    pointer_offset: bool = False
    pointer_x: float = 0.0
    pointer_y: float = 0.0
    # image centre of a head camera relative to the laser spot (mm, right/back = +), entered in the
    # setup wizard before a camera exists; start value of the head camera alignment
    head_camera_offset_x: float = 0.0
    head_camera_offset_y: float = 0.0
    origin: str = "bl"                       # bl, br, tl, tr: where X0 Y0 of the machine is
    enable_z: bool = False
    reverse_z: bool = False
    relative_z_only: bool = True             # G91 Z moves (this machine: absolute Z is not reliable)
    optimize_z: bool = False
    metric: bool = True
    speed_units: str = "mm/min"              # or mm/s (display of all speed fields)
    link_units: bool = True
    # ---- Basic Settings
    tab_pulse_width: float = 0.05
    job_checklist: bool = False
    job_checklist_items: list = field(default_factory=lambda: ["Deckel zu, Schutzbrille", "Absaugung an",
                                                                "Material eben und fest", "Fokus gemessen"])
    frame_continuously: bool = False
    swap_xy: bool = False
    rotary_in_project: bool = False
    # places on the bed the laser must not enter (clamps, screws), in work area mm (origin front left):
    # {"name", "x", "y", "w", "h", "on", "pass"}; pass = it may drive over them with the beam off
    no_go_zones: list = field(default_factory=list)
    scan_offset_enabled: bool = False
    scan_offsets: list = field(default_factory=list)   # [(speed mm/min, line shift mm, initial offset mm)]
    auto_home: bool = False                  # home on connect (moves the head: off by default)
    fast_whitespace: bool = False
    fast_whitespace_speed: float = 10000.0   # mm/min
    jog_with_j: bool = False                 # $J= jogging
    dtr: bool = False
    fire_button: bool = True
    laser_on_framing: bool = False
    framing_power: float = 0.5               # %
    out_of_bounds_warning: bool = True
    gcode_clustering: bool = False
    return_to_finish: bool = False
    finish_x: float = 0.0
    finish_y: float = 0.0
    query_position: bool = True
    air_command: str = "M7"                  # M7, M8 or "none" (no air valve: stock GRBL answers M7 with an error)
    # $22=1 but no switches on the machine (seen on Atomstack and others): never home, the user puts the head
    # into the zero corner (setup wizard, zero point page)
    no_limit_switches: bool = False



    no_z_axis: bool = False
    # Confirmed configuration, never a measurement. A height is valid only for the current live setup.
    focus_setup: dict = field(default_factory=dict)
    # set by the setup wizard: this laser cannot home (no switches or $22=0), its zero point is set by hand
    no_homing: bool = False
    work_offset_x: float = 0.0
    work_offset_y: float = 0.0
    marlin_power: str = "inline"             # Marlin: "inline" (M3 I, S on G1) or "m3" (M3 S / M5 per cut)
    s_max: float = 1000.0
    baud: int = 115200
    transfer_mode: str = "buffered"          # buffered / synchronous
    override_buffer: bool = False
    buffer_size: int = 64
    # ---- G-code
    start_gcode: str = "G90 G21"
    end_gcode: str = ""
    g0_overscan: bool = False
    emit_s_every_g1: bool = False
    fetch_settings_on_connect: bool = False
    check_offsets_on_connect: bool = False
    # ---- Additional Settings (only for the time estimate)
    max_speed_x: float = 10000.0             # mm/min (166.7 mm/s)
    max_speed_y: float = 10000.0
    cut_accel_x: float = 500.0               # mm/s²
    cut_accel_y: float = 500.0
    engrave_accel_x: float = 500.0
    engrave_accel_y: float = 500.0
    rapid_speed: float = 10000.0             # mm/min
    corner_accuracy: float = 0.01
    min_corner_speed: float = 60.0           # mm/min (1 mm/s)
    cut_speed_scale: float = 100.0
    global_speed_scale: float = 100.0
    # ---- Extensions
    api_port_enabled: bool = False
    api_port: int = 19000
    # ---- device kind and connection
    firmware: str = "grbl"                   # grbl, grblhal, fluidnc, grbl_m3, grbl_lpc, marlin, smoothie
    connection: str = "serial"               # serial, tcp, websocket, axolbeam_pi
    address: str = ""                        # COM port, host:port, ws://host:81 or lwpi://host:7420
    auto_connect: bool = False
    pi_pause_on_loss: bool = False           # AxolBeam-Pi: feed hold after 10 s without the PC
    # ---- Custom GCode (empty = the firmware's usual command)
    cmd_laser_on: str = ""                   # replaces "M3 S0" / "M4 S0"
    cmd_laser_off: str = ""                  # replaces "M5 S0"
    cmd_air_on: str = ""
    cmd_air_off: str = ""
    # ---- extra devices: rules "on start / end / pause / error -> action"
    aux_rules: list = field(default_factory=list)   # dicts: event, kind (gcode/macro/url), value, delay
    rotary: dict = field(default_factory=dict)
    # ---- Laser safety (AxolBeam)
    fire_max_power: float = 5.0              # Fire button is locked above this
    # ---- Optimization Settings
    optimize: OptimizeSettings = field(default_factory=OptimizeSettings)

    board_profile_id: str = ""  # local reference marks belong to this setup
    model_id: str = ""  # informational catalog reference only
    area_review: dict = field(default_factory=dict)  # confirmed local size and the reports compared

    # -------------------------------------------------------------- helpers
    def rx_size(self, default: int = 128) -> int:
        """Receive window the streamer counts against. Override Buffer Size: the Target Buffer value
        (never larger than the default 128 bytes of GRBL, so the controller cannot overflow)."""
        if self.override_buffer:
            return int(min(default, max(16, int(self.buffer_size))))
        return default

    def kinematics(self):
        from .estimate import Kinematics
        return Kinematics(accel=min(self.cut_accel_x, self.cut_accel_y),
                          max_rate=min(self.max_speed_x, self.max_speed_y, self.rapid_speed),
                          junction_dev=self.corner_accuracy)

    def max_feed_mm_s(self) -> float:
        """Highest speed any speed field may offer, in mm/s: the larger of $110/$111 (as read from the controller
        or entered in the profile). The same ceiling for every mode."""
        v = max(float(self.max_speed_x or 0.0), float(self.max_speed_y or 0.0))
        return (v if v > 0 else 6000.0) / 60.0

    air_replaced = ""       # no field, never stored: the unknown air command of the file that M7 took the place of

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "DeviceProfile":
        known = {f.name for f in fields(cls)}
        p = cls(**{k: v for k, v in d.items() if k in known and k != "optimize"})
        if p.connection == "laserwerk_pi":
            p.connection = "axolbeam_pi"
        if isinstance(d.get("optimize"), dict):
            ok = {f.name for f in fields(OptimizeSettings)}
            p.optimize = OptimizeSettings(**{k: v for k, v in d["optimize"].items() if k in ok})
        # every file comes through here (import, list of devices, working copy, backup). Any other text could equal a
        # line of a frame, and adapt() would put the own air code in its place
        air = str(p.air_command or "").strip()
        p.air_command = next((a for a in AIR_COMMANDS if a.lower() == air.lower()), "")
        if not p.air_command:
            p.air_command, p.air_replaced = AIR_COMMANDS[0], air
        return p

    @classmethod
    def load(cls, path: str | None = None) -> "DeviceProfile":
        path = path or default_path()
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    return cls.from_dict(json.load(f))
            except (OSError, ValueError, TypeError):
                pass
        return cls()

    def save(self, path: str | None = None) -> None:
        from .fileio import write_text
        path = path or default_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write_text(path, json.dumps(self.to_dict(), indent=1))

    def from_controller(self, settings: dict) -> list[str]:
        """Read From Controller: fill speeds/accelerations from $110 $111 $120 $121 $11 (and $30 $130 $131)."""
        done = []
        m = {110: "max_speed_x", 111: "max_speed_y", 120: "cut_accel_x", 121: "cut_accel_y",
             11: "corner_accuracy", 30: "s_max", 130: "width", 131: "height"}
        for k, name in m.items():
            if k in settings:
                setattr(self, name, float(settings[k]))
                done.append(name)
        if 120 in settings:
            self.engrave_accel_x = float(settings[120])
        if 121 in settings:
            self.engrave_accel_y = float(settings[121])
        self.rapid_speed = min(self.max_speed_x, self.max_speed_y)
        return done


def default_path() -> str:
    from axolbeam import profile_dir
    base = profile_dir()
    return os.path.join(base, "device.json")


def workpiece_offset_note(lines: list[str], expected=None) -> str | None:
    ""
    import re
    bad = []
    for ln in lines:
        m = re.match(r"\[(G5[4-9](?:\.\d)?):\s*([-+0-9.,]+)\]", ln.strip())
        if not m:
            continue
        try:
            vals = [float(v) for v in m.group(2).split(",") if v.strip()]
        except ValueError:
            continue
        if m.group(1) == "G54" and expected and len(vals) >= 2 and \
                all(abs(vals[i] - float(expected[i])) < 0.001 for i in range(2)) and all(abs(v) < 1e-6 for v in vals[2:]):
            continue                    # the offset the setup wizard stored for a machine that counts negative
        if any(abs(v) > 1e-6 for v in vals):
            bad.append(f"{m.group(1)} = {m.group(2)}")
    if not bad:
        return None
    return ("Die Steuerung hat einen Werkstück-Versatz: " + "; ".join(bad) + ". AxolBeam arbeitet am besten mit "
            "G54 = 0,0,0 (Konsole: G10 L2 P1 X0 Y0).")
