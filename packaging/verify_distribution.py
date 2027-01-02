"""Verify every shipped package file matches the staged, release-derived tree."""
import argparse
from pathlib import Path
from zipfile import ZipFile
from tarfile import open as open_tar


parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--stage',required=True,type=Path)
parser.add_argument('--dist',required=True,type=Path)
args=parser.parse_args()
wheels=list(args.dist.glob('*.whl'))
assert len(wheels)==1
expected={str(p.relative_to(args.stage)):p.read_bytes()
          for p in (args.stage/'a2a_crucible').rglob('*') if p.is_file()}
with ZipFile(wheels[0]) as wheel:
    actual={n:wheel.read(n) for n in wheel.namelist() if n.startswith('a2a_crucible/')}
    assert expected==actual,'Wheel files do not match the release-derived SDK.'
sdists=list(args.dist.glob('*.tar.gz'))
assert len(sdists)==1
with open_tar(sdists[0],mode='r:gz') as archive:
    members=archive.getmembers()
    actual={}
    for member in members:
        if not member.isfile():
            continue
        parts=member.name.split('/',1)
        assert len(parts)==2
        name=parts[1]
        if name.startswith('a2a_crucible/'):
            with archive.extractfile(member) as stream:
                actual[name]=stream.read()
        else:
            assert name in ('LICENSE','README.md','pyproject.toml','PKG-INFO'), name
    assert expected==actual,'Source distribution files do not match the release-derived SDK.'
print(f'Wheel and source distribution each contain the {len(expected)} exact released package files.')
