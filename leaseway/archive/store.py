from pathlib import Path
import os
import re
import tempfile

from leaseway.archive.encoding import canonical, decode, digest
from leaseway.errors import Invalid, Missing


class ContentStore:
    def __init__(self, root):
        self.root = Path(root)
        for group in ('recordings', 'handoffs', 'pd-recordings'):
            (self.root / group).mkdir(parents=True, exist_ok=True)

    def list(self, group):
        return sorted(path.stem for path in (self.root / group).glob('*.json')
                      if re.fullmatch(r'[a-f0-9]{64}', path.stem) and path.is_file())

    def save(self, group, data):
        key = digest(data)
        path = self.root / group / (key + '.json')
        if path.exists():
            self.read(group, key)
            return key
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            try:
                handle.write(canonical(data))
                handle.flush()
                os.fsync(handle.fileno())
                handle.close()
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        return key

    def read(self, group, key):
        if not re.fullmatch('[a-f0-9]{64}', key):
            raise Missing('无效的内容编号')
        try:
            data = decode((self.root / group / (key + '.json')).read_bytes())
        except FileNotFoundError as exc:
            raise Missing('没有该内容编号') from exc
        if digest(data) != key:
            raise Invalid('本机内容与编号摘要不符')
        return data
