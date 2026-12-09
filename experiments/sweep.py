"""Run the whole campaign in the VM (from experiments/):  sudo python3 sweep.py
Results land in ~/results/sweep/<mode>_<level>_<app>_r<rep>/ (mode: solo|together, app: name or 'all')."""
import subprocess

APPS = {"mock": "workloads/mock_application.py",
        "incompressible": "workloads/incompressible_application.py",
        "streaming": "workloads/streaming_application.py"}
LEVELS = {"mild": "900M", "tight": "800M"}   # memory.max of each app: the two pressure levels
ZSWAP = "300M"                               # fixed memory.zswap.max of each app
REPEATS = 2


def run(folder, names, mem, zswap):
    cmd = ["python3", "run_apps.py", folder]
    for n in names:
        cmd += ["--app", n, APPS[n], mem, zswap]
    subprocess.run(cmd, check=True)


for r in range(REPEATS):
    for n in APPS:                                   # baseline: no pressure, no budget
        run(f"sweep/solo_none_{n}_r{r}", [n], "max", "max")
    for level, mem in LEVELS.items():
        for n in APPS:                               # each app alone under pressure
            run(f"sweep/solo_{level}_{n}_r{r}", [n], mem, ZSWAP)
        run(f"sweep/together_{level}_all_r{r}", list(APPS), mem, ZSWAP)  # all three at once
