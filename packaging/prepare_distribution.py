"""Stage the exact previously released sender SDK for standard Python packaging."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZipFile


HERE = Path(__file__).resolve().parent


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def release_entry(tag):
    if not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', tag):
        raise SystemExit('Use a reviewed stable version tag.')
    entries = json.loads((HERE/'releases.json').read_text())
    if tag not in entries:
        raise SystemExit('The release tag is not in the reviewed distribution manifest.')
    return entries[tag]


def stage(tag, source, destination):
    release = release_entry(tag)
    commit = subprocess.check_output(['git','rev-parse','HEAD'],cwd=source,text=True).strip()
    if commit != release['commit']:
        raise SystemExit('Release source commit does not match the distribution manifest.')
    destination.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        subprocess.run([sys.executable,'-B',str(source/'make_bundle.py')],cwd=work,check=True)
        bundle = work/'a2a-crucible-sender.zip'
        if sha256(bundle) != release['sender_zip_sha256']:
            raise SystemExit('The generated ZIP differs from the verified GitHub release.')
        with ZipFile(bundle) as archive:
            for info in archive.infolist():
                item=PurePosixPath(info.filename)
                if len(item.parts)<2 or item.parts[0]!='a2a_crucible' or '..' in item.parts:
                    raise SystemExit('Unexpected package path in release ZIP.')
                target=destination.joinpath(*item.parts)
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(archive.read(info))
    version=tag[1:]
    shutil.copyfile(destination/'a2a_crucible/LICENSE',destination/'LICENSE')
    for template,name in [('pyproject.toml.in','pyproject.toml'),('README.pypi.md','README.md')]:
        (destination/name).write_text((HERE/template).read_text().replace('@VERSION@',version))
    print('Staged exact released SDK:',tag,release['sender_zip_sha256'])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tag',required=True)
    parser.add_argument('--source',type=Path)
    parser.add_argument('--stage',type=Path)
    parser.add_argument('--check-manifest',action='store_true')
    args=parser.parse_args()
    if args.check_manifest:
        release_entry(args.tag)
    else:
        if args.source is None or args.stage is None:
            parser.error('provide --source and --stage')
        stage(args.tag,args.source.resolve(),args.stage.resolve())


if __name__=='__main__':
    main()
