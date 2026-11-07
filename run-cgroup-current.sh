# To be run from the host
# copy the folder experiments into the VM
scp -q -P 2222 -r experiments advos@localhost:
# run cgroup-current in the VM 
ssh -p 2222 advos@localhost "experiments/cgroup-current/run.sh"
# Copy the results folder back to the host
scp -q -P 2222 -r advos@localhost:results/cgroup-current results/
