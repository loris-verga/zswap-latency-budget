# To be run from the host (x86 or Mac), while the VM runs (setup/<arch>/run-vm.sh)
# Compiles the kernel inside the VM, installs it there and reboots the VM on it

# Make the script stop at the first error
set -e

# Go to root of repo 
cd "$(dirname "$0")/.."

# Copy the compilation script from the host to the VM
scp -q -P 2222 setup/kernel.config setup/build-in-vm.sh advos@localhost:
# Launch the compilation of the kernel inside the VM
ssh -p 2222 advos@localhost ./build-in-vm.sh
# Reboot the VM
ssh -p 2222 advos@localhost sudo reboot || true
