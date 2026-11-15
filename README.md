## Get started

### Linux x86

```bash
./setup/x86/download-image.sh   # download the Ubuntu image
./setup/x86/run-vm.sh           # create vm disk, swap disk, user and boot the VM on Ubuntu's kernel 
./setup/build-kernel.sh         # in another terminal: build the Linux v7.1 kernel with zswap, cgroups, PSI and eBPF inside the VM (long), install it, reboot
```

### macOS Apple Silicon

```bash
brew install qemu xorriso       # Install qemu (virtualisation program) and xorriso to create the cloud-init seed disk
./setup/arm64/download-image.sh 
./setup/arm64/run-vm.sh 
./setup/build-kernel.sh
```

The VM then reboots on the new kernel (and so will the next `run-vm.sh`). Once it is up, check it:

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

