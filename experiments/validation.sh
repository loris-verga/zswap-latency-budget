# Validation of the trace: the mock application (workloads/mock_application.py, 1 GB) under three kinds of pressure,
# read by analysis/validation.ipynb.
# Run it in the VM: experiments/validation.sh (see the README)
# Results in ~/results/validation/<run>/ (see run_apps.py)
set -e
cd "$(dirname "$0")"
# Pressure inside the cgroup only: limits below the mock's size, so the application's own thread reclaims.
# zswap budget of 100 MB: zswap's shrinker is off (kernel default), so without a budget its compressed pages
# would stay charged to the cgroup and fill its limit until the cgroup's OOM killer.
# At the budget, zswap writes the cgroup's oldest compressed pages back to the swap disk instead.
# 100 MB holds about 400 MB of the mock's pages (compressed about 4:1), enough for what does not fit at 750M.
sudo python3 run_apps.py validation/750M --app mock-application workloads/mock_application.py 750M 100M   # high pressure: about a third of its pages do not fit
sudo python3 run_apps.py validation/900M --app mock-application workloads/mock_application.py 900M 100M   # lower pressure: about a sixth do not fit
# Pressure on the whole VM: four mocks without limits (4 GB for 3.8 GB of RAM), so kswapd reclaims in the
# background, for all four at once; and a small zswap pool (2 % of RAM) so that it fills and zswap writes pages back
# to the swap disk from a kernel thread. No budgets here: the pool limit is what triggers writeback.
sudo python3 run_apps.py validation/global --pool-percent 2 \
    --app mock-1 workloads/mock_application.py max max \
    --app mock-2 workloads/mock_application.py max max \
    --app mock-3 workloads/mock_application.py max max \
    --app mock-4 workloads/mock_application.py max max
