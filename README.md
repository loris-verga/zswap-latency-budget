# Zswap Latency Characterization and Budget Allocation

This repository contains the code of our project for the Advanced Operating Systems course at EPFL.
Under a memory limit, Linux zswap keeps the pages it evicts compressed in memory. The kernel does not measure the time
spent compressing and decompressing them.

In the first part, we trace this time for each cgroup with eBPF, for three workloads (memcached, DuckDB and GAP) under
memory limits. We compare it with the slowdown of each workload and with what the kernel already measures.

In the second part, we build a controller that sets the memory limit of each workload from its memory pressure (PSI),
so that its slowdown stays under a target.

## Installation

The experiments run on Linux 7.1 with zswap on, either on an Ubuntu 24.04 machine or in a QEMU VM.

**Ubuntu 24.04 machine** (the runs of the report, on a server booted with `mem=5G`):
```bash
bash setup/baremetal/install.sh                  # Linux 7.1, zswap with lz4, a 32 GB swapfile
sudo reboot
bash setup/check-config.sh                       # expected values in the comments of the script
bash experiments/workloads/install_workloads.sh  # the workloads, in ~/workloads
```

**QEMU VM** (user `advos`, password `advos`):
```bash
sudo apt install qemu-system-x86 qemu-utils xorriso
sudo usermod -aG kvm $USER                                # then log out and in again
./setup/x86/download-image.sh
./setup/x86/run-vm.sh                                     # terminal 1, the VM console: leave it open
./setup/build-kernel.sh                                   # terminal 2: Linux 7.1 (30 min to 1 h), then the VM reboots
ssh -p 2222 advos@localhost bash < setup/check-config.sh  # "kernel: 6.8..." means the build failed
scp -P 2222 -r experiments advos@localhost:               # again after each change
ssh -p 2222 advos@localhost sudo poweroff
```
The VM has 4 CPUs and 4 GB of memory. `VM_CPUS=12 VM_MEM=24G ./setup/x86/run-vm.sh` gives it 12 CPUs and 24 GB.

**Analysis**, on any machine: `pip install -r requirements.txt`.

## Running workloads

`run_apps.py` runs workloads at the same time, each in its own cgroup with its own limits, and records the trace and
the kernel's counters. From `experiments/`:
```bash
sudo python3 run_apps.py test --app mock workloads/mock_application.py 750M max
```
Each `--app NAME COMMAND MEMORY_MAX ZSWAP_MAX` runs COMMAND in the cgroup `/sys/fs/cgroup/NAME`, with this
`memory.max` and `memory.zswap.max`. `--no-trace` turns the trace off. The results go to `results/test/`. The workloads
are described in [experiments/workloads/README.md](experiments/workloads/README.md).

## Part 1 (tracing)

1. **Runs**, from `experiments/`, one phase after the other (`--dry-run` prints the runs):
   ```bash
   sudo HOME=$HOME python3 campaign.py ref    # then curve, threads, sensitivity, together, overhead
   bash overhead.sh 20                        # cost of the trace on the mock workload
   ```
2. **Analysis**: `analysis/workload_analysis.ipynb` (the three workloads), `analysis/validation.ipynb` and
   `analysis/overhead.ipynb` (the trace).

## Part 2 (controller)

The controller (`experiments/controller.py`) lowers each cgroup's `memory.high` while its memory PSI stays under a
threshold derived from a slowdown target, and raises it when PSI goes above; `python3 controller.py --help` lists its
options. The final settings are `FINAL` at the top of `experiments/controller_runs.sh`.

1. **Runs**, from `experiments/`, in tmux (about 9 h; a run already done is skipped):
   ```bash
   tmux new -s ctrl 'sudo HOME=$HOME bash controller_runs.sh 2>&1 | tee -a ../results/controller_runs.log'
   ```
   Baselines (no limit, fixed limits, together), the final controller at targets 5, 10 and 25 % (alone, together,
   synthetic workloads) and the variant with the pages brought back as a second input (`--signal both`).
2. **Analysis**: `analysis/controller.ipynb` makes the controller figures of the report in
   `analysis/figures/controller/` and prints the numbers of the text. It reads `results/controller_runs.csv`
   (one row per run, in git); set `RAW` at its top to read raw runs from `controller_runs.sh` instead
   (GAP's fixed limits then come from the Part 1 runs, or from the CSV if they are absent). The script reruns only
   the final controller: the earlier versions (versions figure, fit of k) are in the CSV only.

## Project structure

```
├── setup
│   ├── baremetal/install.sh       <- Linux 7.1, zswap and swapfile on Ubuntu 24.04
│   ├── x86, cloud-init            <- QEMU VM
│   ├── build-kernel.sh            <- Builds Linux 7.1 in the VM
│   ├── kernel.config              <- Kernel options
│   └── check-config.sh            <- Checks the kernel, zswap and swap settings
├── experiments
│   ├── trace.bt                   <- eBPF trace: compression and decompression times per cgroup
│   ├── run_apps.py                <- Runs workloads in their cgroups, with the trace
│   ├── campaign.py                <- All the runs of the report, by phase
│   ├── controller.py              <- The controller: memory.high from PSI
│   ├── controller_runs.sh         <- Runs of the controller evaluation
│   ├── overhead.sh                <- Cost of the trace on the mock workload
│   └── workloads                  <- memcached, DuckDB, GAP and synthetic workloads
├── analysis
│   ├── workload_analysis.ipynb    <- Part 1: the three workloads
│   ├── validation.ipynb           <- Part 1: validation of the trace
│   ├── overhead.ipynb             <- Part 1: cost of the trace
│   ├── controller.ipynb           <- Part 2: figures and numbers of the controller
│   ├── long_runs.py               <- Part 2: loads the long runs (slowdown, memory saved)
│   └── figures
├── results                        <- controller_runs.csv: summary of the controller runs
└── vm                             <- VM images and disks
```
