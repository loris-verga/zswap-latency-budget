# Zswap Latency Characterization and Budget Allocation

The experiments run on Linux v7.1, either directly on a bare metal or in an Ubuntu 24.04 VM. 

## Bare metal (Ubuntu 24.04)

```bash
bash setup/baremetal/install.sh     # builds Linux v7.1 next to the current kernel, adds a swapfile
sudo reboot                         # boots v7.1
bash setup/check-config.sh          # expected output: as in the VM's step 5, with /swapfile as the swap device
bash experiments/workloads/install_workloads.sh   # installs the workloads in ~/workloads
```

The workloads are described in [experiments/workloads/README.md](experiments/workloads/README.md). Then run the
experiments from `experiments/` on the machine, as in step 3 of the VM's **Run experiments**. `zswap_s` also boots
with `mem=5G` ([experiments/workloads/calibration.md](experiments/workloads/calibration.md)).

## In a QEMU VM (Linux x86)

- **VM login: user `advos`, password `advos`**
- SSH into the VM: `ssh -p 2222 advos@localhost`

### Setup (done once)

#### 1. Install the tools

```bash
sudo apt install qemu-system-x86 qemu-utils xorriso
sudo usermod -aG kvm $USER          # then log out and in again
```

#### 2. Download the Ubuntu image

```bash
./setup/x86/download-image.sh
```

#### 3. Boot the VM (1st terminal window)

```bash
./setup/x86/run-vm.sh         # this terminal is the VM console: leave it open
```

#### 4. Build the kernel (2nd terminal window)

```bash
./setup/build-kernel.sh         # builds Linux v7.1 (30min - 1h)
# After: don't rerun `run-vm.sh` because the VM reboots by itself in termial 1
```


#### 5. Check the VM

Once the VM has rebooted in terminal 1, check the config **IN TERMINAL 2**:

```bash
ssh -p 2222 advos@localhost bash < setup/check-config.sh
```

Expected output:

```
kernel:     7.1.0
zswap:      Y
compressor: lz4
shrinker:   N
mglru:      not built
page-cluster: 3
swap disk rotational: 0
btf:        /sys/kernel/btf/vmlinux
NAME     TYPE      SIZE USED PRIO
/dev/vdb partition   8G   0B   -2
```

`kernel: 6.8...` means the build failed: look for the error in terminal 2. 

If there is no error, then try to reboot manually the VM by running `ssh -p 2222 advos@localhost sudo reboot`.

### Run experiments (done each time)

#### 1. Start the VM (terminal 1)

```bash
./setup/x86/run-vm.sh
```

The VM has 4 CPUs and 4 GB of RAM by default; on a bigger machine: `VM_CPUS=12 VM_MEM=24G ./setup/x86/run-vm.sh`.

#### 2. Copy the code into the VM (terminal 2, again after each change)

```bash
scp -P 2222 -r experiments advos@localhost:         # copy the experiments/ folder into the VM using SSH
```

#### 3. Run an experiment in the VM 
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

#### 4. Optional: copy the results back on your machine

```bash
scp -P 2222 -r advos@localhost:results/test results/         # in another terminal window
```

#### 5. Stop the VM

```bash
ssh -p 2222 advos@localhost sudo poweroff         # in another terminal window
```
