# Boot the Ubuntu VM. The kernel is installed inside the VM (see setup/build-kernel.sh) and started by GRUB
cd "$(dirname "$0")/../.."

# First run only
# Create the VM disk
[ -f vm/disk.qcow2 ] || qemu-img create -f qcow2 -b base.img -F qcow2 vm/disk.qcow2 20G
# Create the swap disk
[ -f vm/swap.img ] || qemu-img create -f raw vm/swap.img 8G
# Creates the user advos and turns on the swap disk (zswap itself is enabled by the boot options set in setup/build-in-vm.sh)
[ -f vm/seed.iso ] || xorriso -as mkisofs -o vm/seed.iso -V cidata -J -r setup/cloud-init/user-data setup/cloud-init/meta-data

qemu_args=(
    -machine q35,accel=kvm
    -cpu host                       # give the VM the same CPU features as host
    -smp "${VM_CPUS:-4}"             # CPU cores (default 4; ex: VM_CPUS=12 ./setup/x86/run-vm.sh)
    -m "${VM_MEM:-4G}"               # RAM (default 4G; ex: VM_MEM=24G)
    -drive file=vm/disk.qcow2,if=virtio                       # vda: the Ubuntu system disk
    -drive file=vm/swap.img,if=virtio,format=raw              # vdb: the swap disk
    -drive file=vm/seed.iso,if=virtio,format=raw,readonly=on  # vdc: the cloud-init setup CD
    -nic user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:2222-:22
                                    # internet access, and port 2222 on the host goes to SSH in the VM
    -nographic                      # no desktop
)
qemu-system-x86_64 "${qemu_args[@]}"
