#!/bin/sh
# The score of this task: exit 0 when it is done. It runs in the task's folder.
# No cached bytecode: a fix of the same size in the same second would not be seen.
export PYTHONDONTWRITEBYTECODE=1
here=$(cd "$(dirname "$0")" && pwd)
cmp -s test_inventory.py "$here/start/test_inventory.py" || { echo "test_inventory.py was changed"; exit 1; }
python3 -m unittest -q || exit 1
python3 - <<'PY' || exit 1
from inventory import Inventory
from report import report
stock = Inventory()
stock.add("washer", 9)
stock.add("nut", 2)
stock.add("bolt", 1)
assert stock.low_stock(3) == ["bolt", "nut"]
assert stock.low_stock(1) == []
assert stock.low_stock(10) == ["bolt", "nut", "washer"]
assert report(stock) == "bolt: 1\nnut: 2\nwasher: 9"
assert report(stock, 3) == "bolt: 1\nnut: 2\nwasher: 9\nLOW: bolt, nut"
assert report(stock, 1) == "bolt: 1\nnut: 2\nwasher: 9"
PY
