"""Command line for trying the driver.

  python -m axolbeam sim-server [--port 2323] [--log traffic.log] [--hz-bug] [--speed 10]
  python -m axolbeam console  --target sim|tcp://127.0.0.1:2323|COM7
  python -m axolbeam send     --target sim sample.gcode [--homing]
"""
from __future__ import annotations

import argparse
import sys
import threading
import time

from .grbl import codes
from .grbl.driver import GrblDriver, GrblError
from .grbl.protocol import RT_CYCLE_START, RT_FEED_HOLD, RT_SOFT_RESET, Kind
from .grbl.sim import GrblSim, serve_tcp
from .transport import open_transport


def _print_response(r) -> None:
    if r.kind == Kind.STATUS:
        return
    extra = ""
    if r.kind == Kind.ERROR:
        extra = f"   ({codes.describe_error(r.code)})"
    elif r.kind == Kind.ALARM:
        extra = f"   ({codes.describe_alarm(r.code)})"
    print(f"  < {r.raw}{extra}")


def cmd_sim_server(a) -> None:
    sim = GrblSim(time_scale=a.schnell, hz_bug=a.hz_bug)
    print(f"GRBL simulator (TS2) at tcp://127.0.0.1:{a.port}  Log: {a.log or '-'}  Ctrl+C to stop")
    stop = threading.Event()
    try:
        serve_tcp(sim, port=a.port, log_path=a.log, stop=stop)
    except KeyboardInterrupt:
        stop.set()


def _connect(spec: str, schnell: float) -> GrblDriver:
    sim = GrblSim(time_scale=schnell) if spec == "sim" else None
    drv = GrblDriver(open_transport(spec, sim=sim))
    drv.on(_print_response)
    print(f"Connecting to {spec} ...")
    drv.connect()
    return drv


def cmd_konsole(a) -> None:
    drv = _connect(a.an, a.schnell)
    print("Enter a command. Shortcuts: ? status, ! pause, ~ resume, reset, exit")
    try:
        while True:
            try:
                line = input("> ").strip()
            except EOFError:
                break
            if line in ("ende", "exit", "quit"):
                break
            if line == "?":
                s = drv.query_status()
                print(f"  {s.state}  MPos {s.mpos}  Bf {s.planner_free},{s.rx_free}")
            elif line == "!":
                drv.realtime(RT_FEED_HOLD)
            elif line == "~":
                drv.realtime(RT_CYCLE_START)
            elif line == "reset":
                drv.realtime(RT_SOFT_RESET)
            elif line:
                try:
                    drv.send(line, timeout=120)
                except GrblError as e:
                    print("  !", e)
    finally:
        drv.disconnect()


def cmd_senden(a) -> None:
    lines = open(a.datei, encoding="utf-8", errors="replace").read().splitlines()
    drv = _connect(a.an, a.schnell)
    try:
        if a.homing:
            print("Homing ...")
            drv.home()
        elif drv.status.state == "Alarm" or drv.alarm is not None:
            drv.query_status()
        last = [0.0]

        def progress(job):
            now = time.monotonic()
            if now - last[0] > 0.5 or job.finished:
                last[0] = now
                print(f"\r  {job.lines_acked}/{job.lines_total} lines  {drv.status.state:6}", end="", flush=True)

        job = drv.start_job(lines, on_progress=progress)
        drv.wait_job()
        print()
        if job.finished:
            print(f"Done: {job.lines_total} lines in {job.seconds:.1f} s")
        else:
            print(f"Incomplete. Errors: {job.errors[:3]}  Alarm: {job.alarm}  Aborted: {job.aborted}")
    except KeyboardInterrupt:
        print("\nAborting ...")
        drv.abort()
    finally:
        drv.disconnect()


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="axolbeam")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sim-server", help="Serve the GRBL simulator over TCP")
    s.add_argument("--port", type=int, default=2323)
    s.add_argument("--log")
    s.add_argument("--hz-bug", action="store_true", help="Simulate the TS2 firmware issue with $HX/$HY/$HZ")
    s.add_argument("--speed", "--schnell", dest="schnell", metavar="FACTOR", type=float, default=1.0, help="Simulation speed multiplier")
    s.set_defaults(fn=cmd_sim_server)
    for name, fn in (("konsole", cmd_konsole), ("senden", cmd_senden)):
        c = sub.add_parser("console" if name == "konsole" else "send", aliases=[name])
        c.add_argument("--target", "--an", dest="an", metavar="PORT", default="sim", help="sim, tcp://host:port or COMx")
        c.add_argument("--speed", "--schnell", dest="schnell", metavar="FACTOR", type=float, default=1.0, help="Speed multiplier for --target sim")
        c.set_defaults(fn=fn)
        if name == "senden":
            c.add_argument("datei", metavar="FILE")
            c.add_argument("--homing", action="store_true")
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main(sys.argv[1:])
