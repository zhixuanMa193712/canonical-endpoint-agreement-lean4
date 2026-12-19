# SPDX-License-Identifier: Apache-2.0
"""Rebuild Exp67 input files and check project metadata using only retained exports."""
import argparse
import hashlib
import importlib
import json
from pathlib import Path
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
PACKAGES = HERE / 'source_packages'
STUDIES = {66:'intermediate_roots_fix1', 67:'model_candidates',
           73:'strict_key_new_states', 74:'reprover_beam_candidates_fix1'}
PREFIX = 'artifacts/v65/strict_reexecution_fix1/'

def require(test, message):
    if not test:
        raise ValueError(message)

def archive(folder, number):
    entry, = [r for r in json.loads((HERE / 'RESULTS.json').read_bytes())
              if r['archive'].startswith(f'experiment{number}_')]
    path = folder / entry['archive']
    with path.open('rb') as f:
        digest = hashlib.file_digest(f, 'sha256').hexdigest()
    require(digest == entry['sha256'], f'Checksum mismatch for {path}')
    return path, digest

def load_package(number, filename, spec):
    # Limit changes to the imported module in this process. Keep frozen files intact.
    sys.path.insert(0, str(PACKAGES / f'experiment{number}_{STUDIES[number]}'))
    try:
        module = importlib.import_module(filename)
        module.EXP65_RESULTS = dict(spec)
        return module
    finally:
        sys.path.pop(0)

def rebuild(folder, output, spec):
    e = load_package(67, 'build_exp67_inputs', spec)
    path66, _ = archive(folder, 66)
    path67, _ = archive(folder, 67)
    prefix = 'artifacts/v66/intermediate_roots_fix1/'
    refs = 'artifacts/v67/model_candidates/inputs/'
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(path66) as z, zipfile.ZipFile(path67) as old:
        for n in z.namelist():
            if n.startswith(prefix) and n[len(prefix):].startswith(
                    ('frame/', 'frozen/protocol.json', 'qualification/rows/', 'content_store/endpoint_raw/')):
                z.extract(n, tmp)
        root = Path(tmp) / prefix
        recovered = []
        for line in old.read(refs+'pilot.jsonl').splitlines():
            r = json.loads(line)
            raw = r['state'].encode()
            digest = hashlib.sha256(raw).hexdigest()
            require(digest == r['state_sha256'], r['root_id'])
            path = root / 'content_store/endpoint_raw' / digest[:2] / (digest+'.txt')
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
                recovered.append(r['root_id'])
        require(len(recovered) == 4, recovered)
        # The frozen builder checks the qualification hashes, sealed records and sampling frame.
        target = Path(tmp) / 'run'
        args = argparse.Namespace(artifact_root=target, exp65_results=str(folder/spec['name']),
                                  exp66_root=root)
        receipt = e.build(args)
        require((receipt['formal_roots'], receipt['pilot_roots']) == (958,20), 'Unexpected counts')
        matched = {}
        for name in ('formal.jsonl','pilot.jsonl'):
            data = (target/'inputs'/name).read_bytes()
            require(data == old.read(refs+name), name+' differs')
            matched[name] = hashlib.sha256(data).hexdigest()
        report = dict(matched=matched, pilot_texts_from_exp67=recovered, formal=958, pilot=20)
        print(json.dumps(report,indent=2))
        if output:
            output.mkdir(parents=True,exist_ok=False)
            for name in matched:
                (output/name).write_bytes((target/'inputs'/name).read_bytes())
            (output/'verification.json').write_text(json.dumps(report,indent=2)+'\n')

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('data', type=Path, help='folder of result archives')
    p.add_argument('--output', type=Path, help='new directory for the verified input files')
    p.add_argument('--checkouts', type=int, choices=STUDIES, help='run a live checkout check instead')
    p.add_argument('--exp65-root', type=Path, help='working Exp65 fix1 root with local checkout map')
    p.add_argument('--artifact-root', type=Path, help='working root of the selected experiment')
    args = p.parse_args()
    folder = args.data.resolve()
    path, digest = archive(folder, 65)
    spec = dict(name=path.name, sha256=digest, prefix=PREFIX)
    with zipfile.ZipFile(path) as z:
        frame = json.loads(z.read(PREFIX+'frame/repositories.json'))
    for n in STUDIES:
        m = load_package(n, f'verify_exp{n}_checkouts', spec)
        require(m.locate_exp65_results(str(path)) == path, str(n))
        for arm, count in m.EXPECTED_REPOSITORIES.items():
            require(sum(r['frame']==arm for r in frame)==count, str((n,arm)))
        if n == args.checkouts:
            if not args.exp65_root or not args.artifact_root or args.output:
                p.error('use --exp65-root and --artifact-root alone with --checkouts')
            m.verify(argparse.Namespace(artifact_root=args.artifact_root,exp65_root=args.exp65_root,
                                        exp65_results=str(path)))
            return
    print('Exp65 fix1 accepted by checkout readers for Exp66, Exp67, Exp73 and Exp74.')
    rebuild(folder, args.output, spec)

if __name__ == '__main__':
    main()
