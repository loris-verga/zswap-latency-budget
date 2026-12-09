# Boot the Ubuntu VM on Apple Silicon (macOS, needs: brew install qemu xorriso)
# The kernel is installed inside the VM (see setup/build-kernel.sh) and started by GRUB
cd "$(dirname "$0")/../.."

# First run only, same disks as setup/x86/run-vm.sh but a bigger system disk: the arm64 build is about 2.5x larger
[ -f vm/disk.qcow2 ] || qemu-img create -f qcow2 -b base.img -F qcow2 vm/disk.qcow2 30G
[ -f vm/swap.img ] || qemu-img create -f raw vm/swap.img 8G
[ -f vm/seed.iso ] || xorriso -as mkisofs -o vm/seed.iso -V cidata -J -r setup/cloud-init/user-data setup/cloud-init/meta-data

qemu_args=(
    -machine virt,accel=hvf
    -cpu host
    -smp "${VM_CPUS:-4}"
    -m "${VM_MEM:-4G}"
    -drive if=pflash,format=raw,readonly=on,file="$(brew --prefix qemu)/share/qemu/edk2-aarch64-code.fd"
                                    # UEFI firmware, which starts GRUB from the disk
    -drive file=vm/disk.qcow2,if=virtio
    -drive file=vm/swap.img,if=virtio,format=raw
    -drive file=vm/seed.iso,if=virtio,format=raw,readonly=on
    -nic user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:2222-:22
    -nographic
)
qemu-system-aarch64 "${qemu_args[@]}"
