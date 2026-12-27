"""Resume a job that the Pi interrupted (service or Pi restarted, plan 2.7).

The new job comes from the PC with the existing start_here, from the move that belongs to job
line max(0, N - BACK): N acknowledged lines only means "in the controller's buffer", not "burnt",
so up to BACK lines are burnt twice. start_here keeps air, laser mode with S0 and the net Z of the
skipped part and never switches the beam on standing still."""
from __future__ import annotations

from ..core.estimate import parse_moves
from ..core.gcode import start_here
from ..grbl.protocol import clean_gcode_line

# lines_acked counts lines in GRBL's buffers (planner 16 + serial buffer), not burnt ones: in the
# simulator the ack runs 17 lines ahead, more with bigger planners (ESP32 builds). The resume
# starts BACK lines earlier and never less than MIN_BACK.
BACK = 30
MIN_BACK = 25


def resume_lines(lines: list[str], lines_acked: int, back: int = BACK) -> tuple[list[str], int, int]:
    """(new job, raw index of the first line resumed, move index). Line numbers count like the
    driver: only lines that are not empty after cleaning."""
    target = max(0, int(lines_acked) - max(int(back), MIN_BACK))
    raw_index = None
    k = 0
    for i, raw in enumerate(lines):
        if clean_gcode_line(raw):
            if k == target:
                raw_index = i
                break
            k += 1
    if raw_index is None:
        raise ValueError("Ab dieser Stelle ist nichts mehr zu lasern")
    moves = parse_moves(lines)
    move_index = next((i for i, m in enumerate(moves) if m.line >= raw_index), None)
    if move_index is None:
        raise ValueError("Ab dieser Stelle folgt keine Bewegung mehr")
    if move_index == 0:
        return list(lines), raw_index, 0
    return start_here(lines, move_index), raw_index, move_index
