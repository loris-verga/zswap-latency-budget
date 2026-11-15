"""Start and stop the bpftrace process that runs trace.bt.

Used by the harness (run_apps.py) and the controller (mock_controller.py). 
"""
import signal
import subprocess
from pathlib import Path

TRACE = Path(__file__).resolve().parent / "trace.bt"


def start_bpftrace():
    """Start bpftrace on trace.bt and return its process: its stdout is a pipe to read line by line,
    one JSON object per line (-f json), to give to parse_trace."""
    # -B line: bpftrace sends each line as soon as it is written, not in blocks (its stdout is a pipe, not a terminal)
    return subprocess.Popen(["bpftrace", "-B", "line", "-f", "json", str(TRACE)],
                            stdout=subprocess.PIPE, text=True)


def stop_bpftrace(bpftrace):
    """Stop bpftrace (if it still runs) and wait until it has exited. Return its exit code."""
    if bpftrace.poll() is None:
        bpftrace.send_signal(signal.SIGINT)  # same signal as Ctrl-C
    bpftrace.wait()
    return bpftrace.returncode
