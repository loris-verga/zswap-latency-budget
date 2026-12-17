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

1. **Runs**, from `experiments/`, in tmux (the modes of `final.sh` are described at its top):
   ```bash
   sudo HOME=$HOME bash night.sh        # references, fixed limits, first controller
   sudo HOME=$HOME bash final.sh probe  # the final controller
   ```
2. **Figures**, from the repository root, in `analysis/figures/controller/`:
   ```bash
   python3 analysis/figs.py
   python3 analysis/cost.py
   ```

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
│   ├── night.sh, final.sh         <- Runs of the controller evaluation
│   ├── overhead.sh                <- Cost of the trace on the mock workload
│   └── workloads                  <- memcached, DuckDB, GAP and synthetic workloads
├── analysis
│   ├── workload_analysis.ipynb    <- Part 1: the three workloads
│   ├── validation.ipynb           <- Part 1: validation of the trace
│   ├── overhead.ipynb             <- Part 1: cost of the trace
│   ├── long_runs.py, figs.py, cost.py  <- Part 2: figures of the controller
│   └── figures
├── results                        <- Results of the runs (not in the repository)
└── vm                             <- VM images and disks
```
