"""Build/export local synthetic images. Debian downloads only; no AWS/provider calls."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def run(argv):
    return subprocess.check_output(argv, text=True).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    source = Path(__file__).resolve().parent / 'rehearsal-image'
    repo = source.parents[2]
    sha = run(['git', '-C', str(repo), 'rev-parse', 'HEAD'])
    if run(['git', '-C', str(repo), 'status', '--porcelain']):
        raise ValueError('Commit reviewed fixture sources before building')
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    config = None
    for variant in ('old', 'new', 'bad'):
        tag = 'ht-ai-rehearsal-' + sha[:12] + ':' + variant
        subprocess.run(['docker', 'build', '--network', 'default', '--pull=false', '--provenance=false',
                        '--sbom=false', '--platform', 'linux/amd64',
                        '--build-arg', 'SOURCE_SHA=' + sha, '--build-arg', 'VARIANT=' + variant,
                        '-t', tag, str(source)], check=True)
        info = json.loads(run(['docker', 'image', 'inspect', tag]))[0]
        current = {k: info['Config'].get(k) for k in ('User', 'Env', 'Entrypoint', 'Cmd', 'WorkingDir', 'Healthcheck')}
        if config is not None and config != current:
            raise ValueError('Fixture runtime defaults differ')
        config = current
        if info['Architecture'] != 'amd64' or info['Os'] != 'linux':
            raise ValueError('Wrong platform')
        packages = json.loads(run(['docker', 'run', '--rm', '--network', 'none', '--read-only',
            '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true',
            '--entrypoint', 'python', tag, '/check_packages.py']))
        archive = output / (variant + '.tar')
        subprocess.run(['docker', 'save', '--output', str(archive), tag], check=True)
        with archive.open('rb') as stream:
            digest = hashlib.sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b''): digest.update(block)
        rows.append(dict(variant=variant, tag=tag, imageId=info['Id'], size=info['Size'],
                         archive=archive.name, archiveSha256=digest.hexdigest(), ecrDigest=None,
                         packages=packages))
    (output / 'images.json').write_text(json.dumps(dict(sourceSha=sha, images=rows,
        runtimeDefaultsEqual=True, ecrPublished=False, ecrScanned=False), indent=2) + '\n')


if __name__ == '__main__':
    main()
