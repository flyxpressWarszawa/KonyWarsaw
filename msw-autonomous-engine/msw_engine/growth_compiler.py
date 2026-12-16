"""Generate and exhaustively check pure local diagnostic predicates."""
import subprocess
import sys

SIGNALS = ("MAIL", "WAIT", "HOLD", "LOCATION", "CATEGORY", "SEARCH", "REVIEW",
           "AMBIGUOUS", "ROUTER", "MODEL")
MAX_RULES = 64
_CASES = 1 << len(SIGNALS)


def _snapshot(clauses):
    # Only built-in integers can reach the source template. Freeze before use.
    if type(clauses) is not list or len(clauses) > MAX_RULES:
        raise ValueError("rule_count")
    rows = []
    for item in tuple(clauses):
        if type(item) is not list or len(item) != 3:
            raise ValueError("rule_shape")
        row = tuple(item)
        if any(type(n) is not int for n in row):
            raise ValueError("rule_type")
        need, avoid, focus = row
        if not (0 < need < _CASES and 0 <= avoid < _CASES and not need & avoid
                and 0 <= focus < len(SIGNALS) and need & (1 << focus)):
            raise ValueError("rule_mask")
        if row in rows:
            raise ValueError("duplicate_rule")
        rows.append(row)
    return tuple(rows)


def validate(clauses):
    _snapshot(clauses)
    return True


def _render(rows):
    lines = [f"FOCUS = {tuple(t[2] for t in rows)}", "", "def diagnose(mask):",
             f"    if type(mask) is not int or not 0 <= mask < {_CASES}:",
             "        raise ValueError('mask')", "    found = []"]
    for index, (need, avoid, _) in enumerate(rows):
        lines += [f"    if (mask & {need | avoid}) == {need}:",
                  f"        found.append({index})"]
    return ("\n".join(lines) + "\n    return found\n").encode("ascii")


def compile_source(clauses):
    return _render(_snapshot(clauses))


# Each row has at most 64 one-byte indices and a terminator. No file imports
# from the workload or external Python source are permitted.
_HARNESS = b"""
import sys
result = bytearray()
for mask in range(1024):
    row = diagnose(mask)
    if type(row) is not list or len(row) > 64 or any(type(i) is not int or not 0 <= i < 64 for i in row):
        raise SystemExit(2)
    result.extend(row)
    result.append(255)
sys.stdout.buffer.write(result)
"""


def _flags(mask):
    return {i for i in range(len(SIGNALS)) if mask & (1 << i)}


def verify(clauses, installed=None):
    """Match the full ordered output of isolated Python against set semantics."""
    rows = _snapshot(clauses)
    source = _render(rows)
    if installed is not None:
        if type(installed) is not bytes or installed != source:
            raise ValueError("program_drift")
        source = installed
    try:
        run = subprocess.run([sys.executable, "-I", "-S", "-B", "-"],
                             input=source + _HARNESS, env={}, timeout=5,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("compiler_unavailable") from None
    if run.returncode or len(run.stdout) > _CASES * (MAX_RULES + 1):
        raise ValueError("compiler_output")
    tests = [(_flags(need), _flags(avoid)) for need, avoid, _ in rows]
    matrix = []
    for mask in range(_CASES):
        active = _flags(mask)
        matrix.append([i for i, (needed, excluded) in enumerate(tests)
                       if needed <= active and excluded.isdisjoint(active)])
    if run.stdout != b"".join(bytes(row) + b"\xff" for row in matrix):
        raise ValueError("compiler_mismatch")
    return source, [list(row) for row in run.stdout.split(b"\xff")[:-1]]
