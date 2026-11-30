# -*- coding: utf-8 -*-
"""Read-only heuristic scan. Never print matched contents or credential values."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile
import sys

ROOT = Path(__file__).resolve().parents[1]
SKIP = {'.git', 'node_modules', '.venv', '.ruff_cache', 'coverage', '.pytest_cache',
        '__pycache__', 'uploads', 'data', 'private', '.phase7-local'}
PATTERNS = {
    'private_key': re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),
    'provider_key': re.compile(r'\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b'),
    'github_token': re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{30,})\b'),
    'aws_access_id': re.compile(r'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b'),
    'credential_url': re.compile(r'(?:mysql\+pymysql|mongodb(?:\+srv)?)://[^\s:@/]+:([^\s@/]+)@'),
    'secret_assignment': re.compile(
        r'''(?i)\b(?:LLM_API_KEY|EMBEDDING_API_KEY|SESSION_SECRET|JWT_SECRET|THIRD_PARTY_TOKEN|MCP_SERVICE_TOKEN|CRM_MCP_SECRET|DB_PASSWORD|MYSQL_PASSWORD|DEMO_PASSWORD)\s*(?:=(?!=)|:)\s*["']?([^\s"'`#;,}]+)'''),
}
PLACEHOLDERS = {'PASSWORD', 'TEST_PASSWORD', 'CHANGEME', 'YOUR_KEY', 'YOUR_API_KEY',
                '${LLM_API_KEY}', '${SESSION_SECRET}', 'None', 'NULL', 'null', 'fixture-secret'}


def private_path(name):
    path = Path(name)
    return (
        ((path.name == '.env' or path.name.startswith('.env.')) and path.name != '.env.example')
        or path.suffix.lower() in {'.pem', '.key', '.faiss', '.npz', '.db', '.sqlite', '.sqlite3', '.dump', '.log'}
        or path.suffix.lower() == '.sql' and path.parts[:2] != ('backend', 'alembic')
        or any(part in {'uploads', 'data', 'private', '.phase7-local'} for part in path.parts)
    )


def scan(content):
    findings = []
    for lineno, line in enumerate(content.splitlines(), 1):
        for label, pattern in PATTERNS.items():
            for match in pattern.finditer(line):
                if label in ('credential_url', 'secret_assignment'):
                    value = match.group(1)
                    if value in PLACEHOLDERS or value in {'str', 'Optional[str]'} or value.startswith(('${', '<')):
                        continue
                    if label == 'secret_assignment' and re.fullmatch(r'token_hex\(\d+\)', value):
                        continue
                    if label == 'credential_url' and line.lstrip().startswith(('f"', "f'", 'return f"', "return f'")):
                        if value.startswith('{') and match.group(0).split('@', 1)[0].endswith('}'):
                            continue
                    if value == 'SecretStr' and re.search(r"""SecretStr\s*=\s*SecretStr\(["']{2}\)\s*$""", line):
                        continue
                findings.append((lineno, label))
    return sorted(set(findings))


def git(*args, cwd=ROOT):
    return subprocess.run(['git', *args], cwd=cwd, capture_output=True, check=False)


def relative(path):
    return str(path.relative_to(ROOT))


def working_files():
    for directory, folders, files in os.walk(ROOT):
        folders[:] = [name for name in folders if name not in SKIP and not name.startswith('.venv-')]
        for name in files:
            if (name == '.env' or name.startswith('.env.')) and name != '.env.example':
                continue
            yield Path(directory, name)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--require-history', action='store_true')
    args = parser.parse_args()
    risks = 0
    count = 0
    for path in working_files():
        content = path.read_bytes()
        if b'\x00' in content:
            continue
        try:
            text = content.decode('utf-8-sig')
        except UnicodeDecodeError:
            print('SKIP non-UTF8:', relative(path))
            continue
        count += 1
        for line, kind in scan(text):
            risks += 1
            print('REVIEW working-tree:', relative(path), 'line', line, 'type', kind)
    print('Working-tree text files scanned:', count, 'findings:', risks)

    probes = {'.env': True, '.env.local': True, 'backend/.env': True,
              'backend/.env.production': True, 'secret.pem': True, 'backend/secret.key': True,
              'data/knowledge/uploads/raw.txt': True, 'cache/index.faiss': True,
              'private/interview/interview-questions.md': True,
              'private/interview/reference-answers.md': True,
              '.phase7-local/trace.json': True,
              '.env.example': False, 'backend/.env.example': False}
    # Real Git ignore matcher, isolated temporary metadata; no project git init.
    with tempfile.TemporaryDirectory(prefix='sales-copilot-ignore-') as temp:
        init = git('init', '-q', temp)
        if init.returncode:
            print('UNVERIFIED ignore matcher: Git unavailable')
        else:
            for probe, expected in probes.items():
                result = git('--git-dir=' + str(Path(temp) / '.git'),
                             '--work-tree=' + str(ROOT), 'check-ignore', '--no-index', '-q', probe)
                ok = result.returncode in (0, 1) and (result.returncode == 0) == expected
                print(('PASS' if ok else 'FAIL'), 'ignore:', probe)
                risks += not ok

    repo = git('rev-parse', '--show-toplevel')
    if repo.returncode:
        print('UNVERIFIED Git tracking/history: no repository; no untracking or history rewrite performed')
        risks += args.require_history
    else:
        index = git('ls-files', '-z')
        if index.returncode:
            print('UNVERIFIED Git index enumeration')
            risks += args.require_history
        tracked = index.stdout.decode('utf-8', errors='replace').split('\x00')
        for name in filter(None, tracked):
            if private_path(name):
                risks += 1
                print('REVIEW tracked secret-file path:', name)
            staged = git('show', ':' + name)
            if staged.returncode == 0 and b'\x00' not in staged.stdout:
                for line, kind in scan(staged.stdout.decode('utf-8', errors='replace')):
                    risks += 1
                    print('REVIEW staged:', name, 'line', line, 'type', kind)
        shallow = git('rev-parse', '--is-shallow-repository').stdout.strip()
        print('Local reachable history scan; shallow=', shallow == b'true')
        risks += args.require_history and shallow == b'true'
        objects = git('rev-list', '--objects', '--all')
        historical_paths = git('log', '--all', '--format=', '--name-only', '-z', '--no-renames')
        if historical_paths.returncode:
            print('UNVERIFIED historical paths')
            risks += args.require_history
        else:
            for name in sorted(set(historical_paths.stdout.decode('utf-8', errors='replace').split('\x00'))):
                if name and private_path(name):
                    risks += 1
                    print('REVIEW historical secret-file path:', name)
        seen = set()
        blobs = 0
        if objects.returncode:
            print('UNVERIFIED history enumeration')
            risks += args.require_history
        else:
            for row in objects.stdout.splitlines():
                oid = row.split(b' ', 1)[0].decode('ascii')
                if oid in seen:
                    continue
                seen.add(oid)
                if git('cat-file', '-t', oid).stdout.strip() != b'blob':
                    continue
                blobs += 1
                raw = git('cat-file', 'blob', oid)
                if raw.returncode or b'\x00' in raw.stdout:
                    continue
                for line, kind in scan(raw.stdout.decode('utf-8', errors='replace')):
                    risks += 1
                    print('REVIEW history blob:', oid, 'line', line, 'type', kind)
            print('Reachable historical blobs scanned:', blobs)
        print('Remote refs/artifacts/reflogs/LFS and actual CI logs require separate review')
    compose = list(ROOT.glob('*compose*.y*ml'))
    workflows = list((ROOT / '.github/workflows').glob('*.y*ml'))
    print('Compose files:', len(compose), '; CI workflow files:', len(workflows))
    print('UNVERIFIED actual Compose runtime and CI logs; static presence is not log validation')
    print('Heuristic scan only; zero findings is not proof of absence of secrets.')
    return 1 if risks else 0


if __name__ == '__main__':
    sys.exit(main())
