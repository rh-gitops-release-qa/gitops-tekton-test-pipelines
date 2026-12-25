"""Tests for test-image/scripts/pack-logs.py. Every credential here is made up."""
import pathlib
import subprocess
import sys
import tarfile
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).parent.parent / "test-image" / "scripts" / "pack-logs.py"
BODY = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7VJTUt9Us8cKj"
KEY = f"-----BEGIN PRIVATE KEY-----\n{BODY}\n{BODY}\nabcd\n-----END PRIVATE KEY-----\n"
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJhZG1pbiJ9.c2lnbmF0dXJl"
TOKEN = "abcdefghijklmnopqrstuvwxyz0123"
SECRETS = (BODY, JWT, TOKEN)


class PackLogs(unittest.TestCase):
    def pack(self, files, links=()):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            source = tmp / "logs"
            for name, text in files.items():
                (source / name).parent.mkdir(parents=True, exist_ok=True)
                (source / name).write_text(text)
            for name, target in links:
                (source / name).symlink_to(target)
            result = subprocess.run([sys.executable, SCRIPT, source, tmp / "out.tgz", "p"],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            for name, text in files.items():
                self.assertEqual((source / name).read_text(), text, "source was changed")
            with tarfile.open(tmp / "out.tgz") as tar:
                packed = {m.name: tar.extractfile(m).read().decode() for m in tar}
        for text in list(packed.values()) + [result.stderr]:
            for secret in SECRETS:
                self.assertNotIn(secret, text)
        return packed, result.stderr

    def test_ordinary_files_are_unchanged(self):
        files = {"a.log": "ok\n\nno newline at end", "sub/r.xml": "<x name='token: short'/>\n"}
        packed, notes = self.pack(files)
        self.assertEqual(packed, {f"p/{k}": v for k, v in files.items()})
        self.assertEqual(notes, "")

    def test_credential_files_are_left_out(self):
        config = f"apiVersion: v1\nkind: Config\nusers:\n- user:\n    token: {TOKEN}\n"
        packed, notes = self.pack(
            {"kubeconfig": config, "renamed.txt": config, "tls.key": KEY,
             ".dockerconfigjson": "{}", "ok.log": "ok\n"}, links=[("link.txt", "kubeconfig")])
        self.assertEqual(packed, {"p/ok.log": "ok\n"})
        self.assertEqual(notes.count("Not uploading"), 5)

    def test_a_key_under_another_name_is_redacted(self):
        packed, _ = self.pack({"key.txt": KEY, "old.txt": KEY.replace(
            "KEY-----\nMII", "KEY-----\nProc-Type: 4,ENCRYPTED\nDEK-Info: AES-256-CBC,AB12\n\nMII", 1)})
        self.assertEqual(set(packed.values()), {"<REDACTED-PRIVATE-KEY>\n"})

    def test_a_log_that_prints_a_key_keeps_everything_else(self):
        indented = "".join(f"    {line}\n" for line in KEY.splitlines())
        packed, notes = self.pack({"run.log": f"before\n{indented}after\n"})
        self.assertEqual(packed["p/run.log"], "before\n    <REDACTED-PRIVATE-KEY>\nafter\n")
        self.assertIn("run.log", notes)

    def test_a_key_cut_short_does_not_swallow_the_log(self):
        packed, _ = self.pack({"run.log": f"-----BEGIN RSA PRIVATE KEY-----\n{BODY}\nFAIL: the reason\nmore\n"})
        self.assertEqual(packed["p/run.log"], "<REDACTED-PRIVATE-KEY>\nFAIL: the reason\nmore\n")

    def test_credentials_inside_lines(self):
        for line in (f"argocd --auth-token {JWT} app list", f"  token: {TOKEN}",
                     f'{{"token": "{TOKEN}"}}', f"oc login --token=sha256~{TOKEN}",
                     f"client-key-data: {BODY}", f'{{"auths":{{"q":{{"auth":"{BODY}"}}}}}}',
                     f".dockerconfigjson: {BODY}",
                     KEY.replace("\n", "\\n")):
            with self.subTest(line=line[:20]):
                packed, _ = self.pack({"a.log": f"x\n{line}\ny\n"})
                text = packed["p/a.log"]
                self.assertIn("<REDACTED", text)
                self.assertTrue(text.startswith("x\n") and text.endswith("\ny\n"))

    def test_failure_leaves_no_tarball(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = pathlib.Path(tmp, "logs")
            source.mkdir()
            unreadable = source / "a.log"
            unreadable.write_text("x")
            unreadable.chmod(0)
            if __import__("os").access(unreadable, 4):
                self.skipTest("running as root")
            out = pathlib.Path(tmp, "out.tgz")
            result = subprocess.run([sys.executable, SCRIPT, source, out, "p"], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual([p.name for p in pathlib.Path(tmp).iterdir()], ["logs"])


if __name__ == "__main__":
    unittest.main()
