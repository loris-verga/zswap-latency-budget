#!/usr/bin/env bash
# Runs directly on the machine, from the repository: bash setup/baremetal/install.sh
#   1. builds Linux v7.1 from the configuration of the kernel running now plus the
#      project's options, and installs it next to the current kernel
#   2. boot options: zswap on, with lz4
#   3. a 32 GB swapfile, the swap device behind zswap
set -e
cd "$(dirname "$0")/../.."   # root of the repository: the kernel source goes to linux/ (gitignored)

sudo apt-get update
sudo apt-get install -y build-essential flex bison bc libssl-dev libelf-dev dwarves git zstd \
    linux-tools-common linux-tools-generic

[ -d linux ] || git clone --depth 1 --branch v7.1 https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git
cd linux

# Configuration of the running kernel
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

# Boot options: zswap on, with lz4 
echo 'GRUB_CMDLINE_LINUX="$GRUB_CMDLINE_LINUX zswap.enabled=1 zswap.compressor=lz4"' \
    | sudo tee /etc/default/grub.d/99-zswap.cfg > /dev/null
sudo update-grub

# Swapfile (skipped if it already exists, when the script is run again)
if [ ! -f /swapfile ]; then
    sudo fallocate -l 32G /swapfile
    sudo chmod 600 /swapfile
    sudo mkswap /swapfile
    sudo swapon /swapfile
    echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab > /dev/null
fi