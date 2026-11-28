import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

AGENT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AGENT))
import gh_auth  # noqa: E402
from gh_auth import Auth, AuthError, build_env, load, make_jwt, repo_from_remote  # noqa: E402

TOKEN = "ghs_SECRETSECRETSECRET"


class FakeGitHub:
    def __init__(self, token=None, status=201):
        self.calls = []
        self.token = token or {"token": TOKEN, "expires_at": "2026-11-28T20:00:00Z", "permissions": {"contents": "write", "pull_requests": "write", "metadata": "read"},
                               "repository_selection": "selected", "repositories": [{"full_name": "o/r"}]}
        self.status = status

    def __call__(self, method, url, headers, body=None):
        self.calls.append((method, url, headers, body))
        if url.endswith("/app"):
            return 200, {"slug": "acq-planner"}
        return self.status, self.token


class JwtAndEnvTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        cls.key, cls.pub = t / "app.pem", t / "pub.pem"
        subprocess.run(["openssl", "genrsa", "-out", str(cls.key), "2048"], check=True, capture_output=True)
        subprocess.run(["openssl", "rsa", "-in", str(cls.key), "-pubout", "-out", str(cls.pub)], check=True, capture_output=True)
        os.chmod(cls.key, 0o600)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_jwt_is_a_valid_rs256_signature_with_a_short_lifetime(self):
        import base64
        import json
        jwt = make_jwt(12345, self.key, now=1_000_000)
        h, c, s = jwt.split(".")
        pad = lambda x: x + "=" * (-len(x) % 4)  # noqa: E731
        claims = json.loads(base64.urlsafe_b64decode(pad(c)))
        self.assertEqual(claims["iss"], "12345")
        self.assertLessEqual(claims["exp"] - claims["iat"], 600)
        sig = Path(self.tmp.name) / "sig"
        sig.write_bytes(base64.urlsafe_b64decode(pad(s)))
        r = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(self.pub), "-signature", str(sig)],
                           input=f"{h}.{c}".encode(), capture_output=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def environ(self, **over):
        return {"GH_APP_ID": "1", "GH_APP_INSTALLATION_ID": "2", "GH_APP_PRIVATE_KEY_FILE": str(self.key), **over}

    def test_token_is_requested_for_one_repo_with_two_permissions_and_the_identity_is_the_app(self):
        gh = FakeGitHub()
        a = load("git@github.com:o/r.git", self.environ(), http=gh)
        _, url, _, body = gh.calls[-1]
        self.assertTrue(url.endswith("/app/installations/2/access_tokens"))
        self.assertEqual(body, {"repositories": ["r"], "permissions": {"contents": "write", "pull_requests": "write"}})
        self.assertEqual((a.identity, a.remote, a.repo), ("github-app/acq-planner", "https://github.com/o/r.git", "o/r"))
        self.assertNotIn(TOKEN, repr(a))
        self.assertNotIn(TOKEN, a.identity + a.expires_at)

    def test_a_token_wider_than_requested_is_refused(self):
        wide = [
            {"permissions": {"contents": "write", "pull_requests": "write", "administration": "write"}, "repository_selection": "selected", "repositories": [{"full_name": "o/r"}]},
            {"permissions": {"contents": "write", "pull_requests": "write"}, "repository_selection": "all", "repositories": []},
            {"permissions": {"contents": "write", "pull_requests": "write"}, "repository_selection": "selected", "repositories": [{"full_name": "o/r"}, {"full_name": "o/other"}]},
        ]
        for w in wide:
            with self.assertRaisesRegex(AuthError, "wider than requested"):
                load("https://github.com/o/r", self.environ(), http=FakeGitHub({"token": TOKEN, **w}))

    def test_a_token_missing_a_needed_permission_is_refused(self):
        w = {"token": TOKEN, "permissions": {"contents": "read", "pull_requests": "write"}, "repository_selection": "selected", "repositories": [{"full_name": "o/r"}]}
        with self.assertRaisesRegex(AuthError, "lacks contents:write"):
            load("https://github.com/o/r", self.environ(), http=FakeGitHub(w))

    def test_setup_errors_say_what_to_fix(self):
        with self.assertRaisesRegex(AuthError, r"GH_APP_ID.*--as-me"):
            load("https://github.com/o/r", {}, http=FakeGitHub())
        with self.assertRaisesRegex(AuthError, "not found"):
            load("https://github.com/o/r", self.environ(GH_APP_PRIVATE_KEY_FILE="/nope.pem"), http=FakeGitHub())
        loose = Path(self.tmp.name) / "loose.pem"
        loose.write_bytes(self.key.read_bytes())
        os.chmod(loose, 0o644)
        with self.assertRaisesRegex(AuthError, "chmod 600"):
            load("https://github.com/o/r", self.environ(GH_APP_PRIVATE_KEY_FILE=str(loose)), http=FakeGitHub())
        with self.assertRaisesRegex(AuthError, "did not issue"):
            load("https://github.com/o/r", self.environ(), http=FakeGitHub(status=404))

    def test_subprocess_env_uses_only_the_app_token(self):
        base = {"PATH": "/usr/bin", "GITHUB_TOKEN": "owner", "GH_TOKEN": "owner", "SSH_AUTH_SOCK": "/agent", "GIT_ASKPASS": "x", "HOME": "/h"}
        env = build_env(TOKEN, base)
        self.assertEqual(env["GH_TOKEN"], TOKEN)
        self.assertNotIn("GITHUB_TOKEN", env)
        self.assertNotIn("SSH_AUTH_SOCK", env)
        self.assertNotIn("GIT_ASKPASS", env)
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.devnull)  # no insteadOf rewrite to the owner's ssh key
        self.assertEqual(env["GIT_CONFIG_VALUE_1"], "")        # credential.helper cleared: no keychain fallback
        self.assertEqual(env["GIT_CONFIG_KEY_1"], "credential.helper")
        self.assertTrue(env["GIT_CONFIG_VALUE_0"].startswith("AUTHORIZATION: basic "))
        self.assertNotIn(TOKEN, env["GIT_CONFIG_VALUE_0"])  # only base64 of x-access-token:<token>
        self.assertEqual(env["PATH"], "/usr/bin")

    def test_redact_removes_the_token(self):
        a = Auth(secrets=(TOKEN,))
        self.assertEqual(a.redact(f"fatal: https://x:{TOKEN}@github.com"), "fatal: https://x:***@github.com")


class RemoteTest(unittest.TestCase):
    def test_repo_from_remote(self):
        for u in ("git@github.com:o/r.git", "https://github.com/o/r.git", "https://github.com/o/r", "https://github.com/o/r/"):
            self.assertEqual(repo_from_remote(u), "o/r")
        with self.assertRaises(AuthError):
            repo_from_remote("https://gitlab.com/o/r.git")


if __name__ == "__main__":
    unittest.main()
