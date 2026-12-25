#!/usr/bin/env python3
"""Pack a log directory into a .tar.gz without the credentials in it.

Usage: pack-logs.py <source-dir> <tarball> <prefix>

Log bundles go to a public registry. Files that are credentials (a kubeconfig, a registry
login, a file named like a key) are left out. A credential inside any other file is replaced with
<REDACTED...>, because that file is usually the log of the failure someone has to read, and
several suites print throwaway keys and session tokens. The source directory is not changed:
a suite may still be using it.

Each file left out or redacted is named on stderr. If anything goes wrong there is no
tarball and the exit status is not 0, so nothing unchecked can be uploaded.
"""
import os
import re
import sys
import tarfile
import tempfile

NAME = re.compile(r"^(kubeconfig.*|.*[.-]kubeconfig|\.?dockerconfig(json)?|\.dockercfg"
                  r"|id_(rsa|ed25519|ecdsa)|ssh-privatekey|.*\.key)$")
KEY_BEGIN = rb"-----BEGIN [A-Z ]*PRIVATE KEY-----"
KEY_END = rb"-----END [A-Z ]*PRIVATE KEY-----"
KEY_START, KEY_STOP = re.compile(KEY_BEGIN), re.compile(KEY_END)
BASE64 = re.compile(rb"^[A-Za-z0-9+/]+={0,2}$")
KUBECONFIG_START = re.compile(rb"\s*(---\s+)?(apiVersion|kind|clusters|contexts|current-context|preferences|users):")
HEAD = 1 << 20
MAX_KEY_LINES = 200

REDACTIONS = [
    # JSON web tokens: service account, Argo CD and OIDC sessions.
    (re.compile(rb"eyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]*"), b"<REDACTED-JWT>"),
    (re.compile(rb"\bsha256~[\w-]{20,}"), b"<REDACTED-TOKEN>"),
    (re.compile(rb"((?:client-key|client-certificate)-data\"?:\s*\"?)[A-Za-z0-9+/=]{16,}"),
     rb"\1<REDACTED>"),
    (re.compile(rb"(\\?\"auth\\?\"\s*:\s*\\?\")[A-Za-z0-9+/=]{8,}"), rb"\1<REDACTED>"),
    (re.compile(rb"(\.dockerconfigjson\"?\s*[:=]\s*\"?)[A-Za-z0-9+/=]{16,}"), rb"\1<REDACTED>"),
    (re.compile(rb"(^\s*token:\s*\"?|\"token\"\s*:\s*\")[\w.~-]{20,}"), rb"\1<REDACTED-TOKEN>"),
    # A key on one line, with its line breaks escaped.
    (re.compile(KEY_BEGIN + rb".*?" + KEY_END), b"<REDACTED-PRIVATE-KEY>"),
]


def redact(source, copy):
    """Copy the file with every credential replaced. Returns how many there were."""
    found = 0
    key_lines = 0       # lines left that may still belong to a key block
    for line in source:
        if key_lines:
            if KEY_STOP.search(line):
                key_lines = 0
                continue
            # A key line is one base64 word, maybe with a timestamp or a pipe in front.
            words = line.split()
            if (not words or (BASE64.match(words[-1]) and (len(words) == 1 or len(words[-1]) >= 40))
                    or re.search(rb"\b(Proc-Type|DEK-Info): ", line)):
                key_lines -= 1
                continue
            key_lines = 0       # cut short: do not swallow the rest of the log
        for pattern, replacement in REDACTIONS:
            line, n = pattern.subn(replacement, line)
            found += n
        line, n = KEY_START.subn(b"<REDACTED-PRIVATE-KEY>", line)
        if n:
            found += n
            key_lines = MAX_KEY_LINES
        copy.write(line)
    return found


def is_credential_file(path):
    if NAME.match(os.path.basename(path)) or NAME.match(os.path.basename(os.path.realpath(path))):
        return True
    with open(path, "rb") as f:
        head = f.read(HEAD)
    return bool(KUBECONFIG_START.match(head)
                and re.search(rb"(?m)^kind:\s*Config\s*$", head)
                and re.search(rb"(?m)^users:", head))


def add(tar, path, arcname):
    """Add a redacted copy of a file. Returns how many credentials were in it."""
    with open(path, "rb") as source, tempfile.TemporaryFile() as copy:
        found = redact(source, copy)
        info = tar.gettarinfo(path, arcname)
        info.type, info.linkname, info.size = tarfile.REGTYPE, "", copy.tell()
        copy.seek(0)
        tar.addfile(info, copy)
    return found


def main():
    if len(sys.argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    source, tarball, prefix = sys.argv[1:]
    partial = tarball + ".partial"
    try:
        with tarfile.open(partial, "w:gz") as tar:
            for root, dirs, files in os.walk(source):
                dirs.sort()
                for name in sorted(files):
                    path = os.path.join(root, name)
                    relative = os.path.relpath(path, source)
                    if not os.path.isfile(path):
                        continue        # a socket, a fifo or a dangling link
                    if is_credential_file(path):
                        print(f"Not uploading {relative}: it is a credential", file=sys.stderr)
                        continue
                    found = add(tar, path, os.path.join(prefix, relative))
                    if found:
                        print(f"Redacted {found} credential(s) in {relative}", file=sys.stderr)
        os.replace(partial, tarball)
    except BaseException:
        if os.path.exists(partial):
            os.remove(partial)
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
