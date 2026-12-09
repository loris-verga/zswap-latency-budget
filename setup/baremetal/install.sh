#!/usr/bin/env bash
# Runs directly on the machine (Ubuntu 24.04, no QEMU), from the repository: bash setup/baremetal/install.sh
#   1. builds Linux v7.1 from the configuration of the kernel running now (so the machine's drivers are kept) plus the
#      project's options (setup/kernel.config), and installs it next to the current kernel, which stays installed
#   2. boot options: zswap on, with lz4. The new kernel is booted once, at the next reboot only: if it panics, the
#      machine restarts by itself (panic=10) on the current kernel; if it freezes, a reset does the same
#   3. a 32 GB swapfile, the swap device behind zswap
set -e
cd "$(dirname "$0")/../.."   # root of the repository: the kernel source goes to linux/ (gitignored)

# Same packages as build-in-vm.sh, plus zstd (Ubuntu's configuration compresses the modules with it)
# and bpftool (linux-tools), used by run_apps.py
sudo apt-get update
sudo apt-get install -y build-essential flex bison bc libssl-dev libelf-dev dwarves git zstd \
    linux-tools-common linux-tools-generic

[ -d linux ] || git clone --depth 1 --branch v7.1 https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git
cd linux

# Configuration of the running kernel, reduced to the modules loaded now (the drivers this machine uses):
# a build of tens of minutes instead of hours
cp /boot/config-"$(uname -r)" .config
yes '' | make localmodconfig
# Ubuntu's configuration names Canonical's key files, which are not in the source: without this the build fails
scripts/config --set-str SYSTEM_TRUSTED_KEYS "" --set-str SYSTEM_REVOCATION_KEYS ""
# Add the project's options (zswap, cgroups, PSI, eBPF, ...)
scripts/kconfig/merge_config.sh -m .config ../setup/kernel.config
make olddefconfig

make -j"$(nproc)"

# Install the modules and the kernel in /boot (Ubuntu creates the initramfs and adds the kernel to GRUB)
sudo make modules_install INSTALL_MOD_STRIP=1
sudo make install

# Boot options: zswap on, with lz4; GRUB_DEFAULT=saved lets grub-set-default and grub-reboot choose the kernel.
# panic=10: a kernel that panics at boot (ex: it does not find the disk) restarts after 10 s,
# and grub-reboot (below) then brings back the current kernel, without a reset from the portal
printf '%s\n' 'GRUB_DEFAULT=saved' \
    'GRUB_CMDLINE_LINUX="$GRUB_CMDLINE_LINUX zswap.enabled=1 zswap.compressor=lz4 panic=10"' \
    | sudo tee /etc/default/grub.d/99-zswap.cfg > /dev/null
sudo update-grub
MENU="Advanced options for Ubuntu>Ubuntu, with Linux"
NEW=$(make -s kernelrelease)
sudo grub-set-default "$MENU $(uname -r)"   # default: the current kernel
sudo grub-reboot "$MENU $NEW"               # next boot only: the new kernel

# Swapfile (skipped if it already exists, when the script is run again)
if [ ! -f /swapfile ]; then
    sudo fallocate -l 32G /swapfile
    sudo chmod 600 /swapfile
    sudo mkswap /swapfile
    sudo swapon /swapfile
    echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab > /dev/null
fi

echo "Now: sudo reboot. Once 'uname -r' prints $NEW, make it the default kernel:"
echo "  sudo grub-set-default \"$MENU $NEW\""
