# Zswap Latency Characterization and Budget Allocation

Experiments run in an Ubuntu 24.04 VM (QEMU) on a Linux v7.1 kernel built inside the VM.

- **VM login: user `advos`, password `advos`**
- SSH into the VM: `ssh -p 2222 advos@localhost`
- In the commands below, `<arch>` is `x86` (for Linux x86/Windows) or `arm64` (for macOS Apple Silicon)

## Setup (done once)

### 1. Install the tools

**Linux x86**

```bash
sudo apt install qemu-system-x86 qemu-utils xorriso
sudo usermod -aG kvm $USER          # then log out and in again
```

**Windows x86 (ONLY using WSL2 on Windows 11)**: everything runs in the WSL Ubuntu terminal, with the Linux x86 scripts. `nestedVirtualization=true` needs to be set in the `.wslconfig` file. Clone the repository inside WSL in the root `~/`, not under `/mnt/c`.

```bash
sudo apt install qemu-system-x86 qemu-utils xorriso
sudo usermod -aG kvm $USER         # then `wsl --shutdown` in PowerShell and restart a Ubuntu terminal
```

`ls -l /dev/kvm` must list the file, otherwise nested virtualization is off in WSL.

**macOS Apple Silicon**

```bash
brew install qemu xorriso
```

### 2. Download the Ubuntu image

```bash
./setup/<arch>/download-image.sh
```

### 3. Boot the VM (1st terminal window)

```bash
./setup/<arch>/run-vm.sh         # this terminal is the VM console: leave it open
```

### 4. Build the kernel (2nd terminal window)

```bash
./setup/build-kernel.sh         # builds Linux v7.1 (30min - 1h)
# After: don't rerun `run-vm.sh` because the VM reboots by itself in termial 1
```


### 5. Check the VM

Once the VM has rebooted in terminal 1, check the config **IN TERMINAL 2**:

```bash
ssh -p 2222 advos@localhost bash < setup/check-config.sh
```

Expected output:

```
kernel:     7.1.0
zswap:      Y
compressor: lz4
btf:        /sys/kernel/btf/vmlinux
NAME     TYPE      SIZE USED PRIO
/dev/vdb partition   8G   0B   -2
```

`kernel: 6.8...` means the build failed: look for the error in terminal 2. 

If there is no error, then try to reboot manually the VM by running `ssh -p 2222 advos@localhost sudo reboot`.

## Run experiments (done each time)

### 1. Start the VM (terminal 1)

```bash
./setup/<arch>/run-vm.sh
```

The VM has 4 CPUs and 4 GB of RAM by default; on a bigger machine: `VM_CPUS=12 VM_MEM=24G ./setup/<arch>/run-vm.sh`.

### 2. Copy the code into the VM (terminal 2, again after each change)

```bash
scp -P 2222 -r experiments advos@localhost:         # copy the experiments/ folder into the VM using SSH
```

### 3. Run an experiment in the VM 
**TODO: will change after the addition of the 3 applications**

```bash
ssh -p 2222 advos@localhost
cd experiments
sudo python3 run_apps.py test --app test workloads/mock_application.py 750M max
```

- `test`: results folder, written to `~/results/test` in the VM.
- `--app NAME WORKLOAD MEMORY_MAX ZSWAP_MAX`: one application in cgroup `/sys/fs/cgroup/NAME`, with its `memory.max` and `memory.zswap.max`. WORKLOAD is an executable with its arguments, quoted together if there are any. The workloads are described in [experiments/workloads/README.md](experiments/workloads/README.md).
- `--no-trace`: run without eBPF (tracing overhead).
- `--pool-percent P`: zswap pool limit for this run.

To watch the eBPF and kernel measurements live (mock controller), in a second SSH session while a workload runs:

```bash
cd experiments
sudo python3 mock_controller.py /sys/fs/cgroup/test
```

### 4. Optional: copy the results back on your machine

```bash
scp -P 2222 -r advos@localhost:results/test results/         # in another terminal window
```

### 5. Stop the VM

```bash
ssh -p 2222 advos@localhost sudo poweroff         # in another terminal window
```

## Cluster (Ubuntu 24.04, without QEMU)

On a machine with root access, the experiments run directly on it, without the VM:

```bash
bash setup/baremetal/install.sh     # builds and installs Linux v7.1 next to the current kernel, adds a swapfile
sudo reboot                         # boots v7.1 once; if it fails, the next boot is on the current kernel
bash setup/check-config.sh          # same expected output, with /swapfile as the swap device
sudo grub-set-default "..."         # command printed by install.sh: makes v7.1 the default kernel
```

Then run the experiments as in step 3 above, from `experiments/` on the machine. The results go to `results/` in the repository.

**Warning:** if v7.1 panics at boot, the machine restarts by itself on the current kernel (`panic=10`). If it freezes without a panic, the machine needs a reset from the iccluster portal (or an admin) to come back on the current kernel.
