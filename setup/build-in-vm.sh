#!/usr/bin/env bash
# Runs inside the VM (copied there by build-kernel.sh), x86 or arm64: defconfig picks the VM's architecture
set -e

# Wait for the first boot setup (cloud-init) to finish, it also uses apt
cloud-init status --wait > /dev/null
sudo apt-get update
sudo apt-get install -y build-essential flex bison bc libssl-dev libelf-dev dwarves git

[ -d linux ] || git clone --depth 1 --branch v7.1 https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git
cd linux

# Create the file .config using the default config for the architecture
make defconfig
# Adds the settings a kernel needs to run inside a virtual machine (virtio drivers)
make kvm_guest.config
# Add the project's options (zswap, cgroups, PSI, eBPF, ...)
scripts/kconfig/merge_config.sh -m .config ../kernel.config
make olddefconfig

make -j"$(nproc)"

# Install the modules and the kernel in /boot.
# Ubuntu then creates the initramfs and adds the kernel to GRUB, as the newest one it boots by default
sudo make modules_install INSTALL_MOD_STRIP=1
sudo make install

# Boot options: turn zswap on, with lz4
echo 'GRUB_CMDLINE_LINUX="$GRUB_CMDLINE_LINUX zswap.enabled=1 zswap.compressor=lz4"' \
    | sudo tee /etc/default/grub.d/99-zswap.cfg > /dev/null
sudo update-grub
