#!/usr/bin/env bash
# Boot the Ubuntu VM with the specific kernel with options

# First run only
# Create the VM disk
[ -f vm/disk.qcow2 ] || qemu-img create -f qcow2 -b base.img -F qcow2 vm/disk.qcow2 20G # 
# Create the swap disk 
[ -f vm/swap.img ] || qemu-img create -f raw vm/swap.img 8G
# Creates the user advos and turns on the swap disk (zswap itself is enabled by the boot options below)
[ -f vm/seed.iso ] || xorriso -as mkisofs -o vm/seed.iso -V cidata -J -r cloud-init/user-data cloud-init/meta-data

# Boot the kernel directly
qemu_args=(
    -machine q35,accel=kvm
    -cpu host                       # give the VM the same CPU features as host
    -smp 4                          # 4 CPU cores
    -m 4G                           # 4 GB of RAM
    -kernel linux/arch/x86/boot/bzImage   # boot our custom kernel instead of Ubuntu's own
    -append "root=/dev/vda1 rw console=ttyS0 zswap.enabled=1 zswap.compressor=lz4"
                                    # kernel boot options: vda1: in which partition ubuntu is installed
                                    # rw, write access for the kernel on the partition 
                                    # tty => send next command
                                    # zswap: enables zswap
    -drive file=vm/disk.qcow2,if=virtio                       # vda: the Ubuntu system disk
    -drive file=vm/swap.img,if=virtio,format=raw              # vdb: the swap disk
    -drive file=vm/seed.iso,if=virtio,format=raw,readonly=on  # vdc: the cloud-init setup CD
    -nic user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:2222-:22
                                    # internet access, and port 2222 on the host goes to SSH in the VM
    -nographic                      # no desktop
)
qemu-system-x86_64 "${qemu_args[@]}"
