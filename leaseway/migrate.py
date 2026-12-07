"""``python3 -m leaseway.migrate`` 入口 shim。"""

from leaseway.migration.cli import main

if __name__ == '__main__':
    raise SystemExit(main())
