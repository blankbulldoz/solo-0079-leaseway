import argparse
import os
from pathlib import Path

from leaseway.web.server import make_server


def main():
    parser = argparse.ArgumentParser(description='启动租径浏览器工作台')
    parser.add_argument('--port', type=int, default=8179)
    parser.add_argument('--data', type=Path,
                        default=Path(os.environ.get('LEASEWAY_DATA', '.leaseway-data')))
    args = parser.parse_args()
    with make_server('127.0.0.1', args.port, args.data) as server:
        print(f'租径 http://127.0.0.1:{server.server_port}/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
