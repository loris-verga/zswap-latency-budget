#!/usr/bin/env bash

# Clone the Linux tree specified in the instructions
git clone --depth 1 --branch v7.1 https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git

cd linux

# Create the file .config using the default config for the architecture 
make defconfig

# Adds the settings a kernel needs to run inside a virtual machine. 
# Turns on the virtio drivers. 
make kvm_guest.config

# Modify .config 
# Activate Zswap 
# Activate Zsmalloc, used to store compressed objects
# MEMCG: memory controller of cgroupv2, provides memory.max, memory.high, memory.stat, memory.zswap.max
# PSI: Pressure Stall Information 
# BPF Syscall, Enable bpf() syscall, which loads eBPF Programs and creates maps
# BPF JIT, Compiles eBPF bytecode to native machine code instead of interpreting it.
# BPF_EVENTS, lets eBPF programs attach to kprobes and tracepoints
# DEBUG_INFO_DWARF_TOOLCHAIN_DEFAULT, turns on debug info, which BTF is generated from
# DEBUG_INFO_BTF, Embeds BTF, a compact description of kernel types
# KPROBES, used for kernel tracing
# KPROBE_EVENTS, lets tracing tools create kprobes at runtime (used by bpftrace)
# FTRACE, the kernel tracing framework
# FUNCTION_TRACER, traces kernel function entries 
# CRYPTO_LZ4, CRYPTO_ZSTD, the compression algorithms
# ISO9660_FS, JOLIET, options need in order to read the cloud-init seed disk of the VM
# VFAT_FS, NLS_CODEPAGE_437, NLS_ISO8859_1, mount the Ubuntu image's /boot/efi partition
# SQUASHFS, SQUASHFS_XZ, SQUASHFS_ZSTD, mount snap packages so snapd starts without errors
scripts/config \
    -e ZSWAP -e ZSMALLOC -e MEMCG -e PSI \
    -e BPF_SYSCALL -e BPF_JIT -e BPF_EVENTS \
    -e DEBUG_INFO_DWARF_TOOLCHAIN_DEFAULT -e DEBUG_INFO_BTF \
    -e KPROBES -e KPROBE_EVENTS -e FTRACE -e FUNCTION_TRACER \
    -e CRYPTO_LZ4 -e CRYPTO_ZSTD \
    -e ISO9660_FS -e JOLIET -e VFAT_FS -e NLS_CODEPAGE_437 -e NLS_ISO8859_1 \
    -e SQUASHFS -e SQUASHFS_XZ -e SQUASHFS_ZSTD

# Resolve dependencies
make olddefconfig

make -j$(nproc)
