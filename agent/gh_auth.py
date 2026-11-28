"""GitHub credentials for the planning agent: a GitHub App installation token instead of the owner's login.

Why: with `gh` logged in as the owner, the agent can do anything the owner can, including merging its own PR.
This module mints a token that is
  - issued to a GitHub App installed on this one repository (not to a person),
  - limited to contents:write + pull_requests:write on this one repo (requested explicitly, and checked on the way back),
  - valid for one hour, never written to disk, never printed or audited (only the App's name and expiry are).
It also builds a subprocess environment in which git and gh can use ONLY that token: the owner's keychain, ssh keys,
global git config (e.g. `insteadOf` rewrites to ssh) and stored gh login are not consulted.

What it can NOT do: GitHub gives a token that can push a branch (contents:write) the ability to merge, too.
The merge limit has to come from the repository ruleset (see README, "Agent GitHub identity").

Setup variables (see .env.example): GH_APP_ID, GH_APP_INSTALLATION_ID, GH_APP_PRIVATE_KEY_FILE.
Signing uses the system `openssl`, so there is no new Python dependency.
"""
import base64
import json
import os
import re
import stat
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

API = "https://api.github.com"
PERMISSIONS = {"contents": "write", "pull_requests": "write"}
ALLOWED_GRANTED = set(PERMISSIONS) | {"metadata"}  # metadata:read is always added by GitHub
STRIPPED_ENV = ("GITHUB_TOKEN", "GH_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GIT_ASKPASS", "SSH_AUTH_SOCK")


class AuthError(RuntimeError):
    pass


@dataclass
class Auth:
    """What open_pr needs to act as the App. `remote` is the https URL used for fetch/ls-remote/push."""
    env: dict = field(default_factory=dict, repr=False)
    remote: str | None = None
    repo: str | None = None
    identity: str = ""
    expires_at: str = ""
    secrets: tuple = field(default=(), repr=False)

    def redact(self, text: str) -> str:
        for s in self.secrets:
            if s:
                text = text.replace(s, "***")
        return text


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def make_jwt(app_id, key_file, now=None) -> str:
    now = int(now if now is not None else time.time())
    head = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = _b64(json.dumps({"iat": now - 60, "exp": now + 540, "iss": str(app_id)}).encode())
    r = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key_file)], input=f"{head}.{claims}".encode(), capture_output=True)
    if r.returncode != 0:
        raise AuthError("could not sign with the private key: " + r.stderr.decode(errors="replace").strip()[:200])
    return f"{head}.{claims}.{_b64(r.stdout)}"


def _http(method, url, headers, body=None):
    req = urllib.request.Request(url, method=method, headers=headers, data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def repo_from_remote(url: str) -> str:
    """'git@github.com:o/r.git' or 'https://github.com/o/r(.git)' -> 'o/r'."""
    m = re.search(r"github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", url.strip())
    if not m:
        raise AuthError(f"origin {url!r} is not a github.com repository")
    return f"{m.group(1)}/{m.group(2)}"


def build_env(token: str, base_env=None) -> dict:
    """The complete environment for git/gh subprocesses acting as the App."""
    env = {k: v for k, v in (base_env if base_env is not None else os.environ).items() if k not in STRIPPED_ENV}
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    env.update({
        "GH_TOKEN": token, "GH_PROMPT_DISABLED": "1", "GIT_TERMINAL_PROMPT": "0",
        "GH_CONFIG_DIR": tempfile.mkdtemp(prefix="gh-agent-"),          # not the owner's stored login
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",    # not the owner's insteadOf/credential/signing config
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader", "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}",
        "GIT_CONFIG_KEY_1": "credential.helper", "GIT_CONFIG_VALUE_1": "",  # a rejected token must fail, not fall back to the keychain
    })
    return env


def load(origin_url: str, environ=None, http=_http, now=None) -> Auth:
    """Mint an installation token scoped to this repo. Raises AuthError with what to fix."""
    e = os.environ if environ is None else environ
    missing = [k for k in ("GH_APP_ID", "GH_APP_INSTALLATION_ID", "GH_APP_PRIVATE_KEY_FILE") if not e.get(k)]
    if missing:
        raise AuthError(f"{', '.join(missing)} not set. See README 'Agent GitHub identity', or pass --as-me to use your own gh login.")
    key = Path(e["GH_APP_PRIVATE_KEY_FILE"]).expanduser()
    if not key.is_file():
        raise AuthError(f"private key file {key} not found")
    if key.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise AuthError(f"{key} is readable by other users; run: chmod 600 {key}")
    repo = repo_from_remote(origin_url)
    owner, name = repo.split("/")
    headers = {"Authorization": f"Bearer {make_jwt(e['GH_APP_ID'], key, now)}", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "acq-onboarding-planner"}
    status, app = http("GET", f"{API}/app", headers)
    if status != 200:
        raise AuthError(f"GitHub rejected the App credentials ({status}): {app.get('message', '')}")
    status, tok = http("POST", f"{API}/app/installations/{e['GH_APP_INSTALLATION_ID']}/access_tokens", headers,
                       {"repositories": [name], "permissions": PERMISSIONS})
    if status != 201 or not tok.get("token"):
        raise AuthError(f"GitHub did not issue a token ({status}): {tok.get('message', '')}")
    # Trust but verify: refuse a token that is wider than what was asked for.
    granted = set((tok.get("permissions") or {}))
    repos = [r.get("full_name") for r in tok.get("repositories") or []]
    if not granted <= ALLOWED_GRANTED or tok.get("repository_selection") != "selected" or repos != [repo]:
        raise AuthError(f"token is wider than requested (permissions {sorted(granted)}, repositories {repos}); refusing to use it")
    if (tok.get("permissions") or {}).get("contents") != "write" or (tok.get("permissions") or {}).get("pull_requests") != "write":
        raise AuthError("token lacks contents:write or pull_requests:write; check the App's permissions and re-accept them on the installation")
    token = tok["token"]
    return Auth(env=build_env(token), remote=f"https://github.com/{owner}/{name}.git", repo=repo,
                identity=f"github-app/{app.get('slug', '?')}", expires_at=tok.get("expires_at", ""), secrets=(token,))
