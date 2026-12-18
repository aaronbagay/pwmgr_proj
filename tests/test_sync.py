import subprocess

import pytest

from pwmgr.crypto import DecryptionError
from pwmgr.sync import SyncConflict, SyncError, sync
from pwmgr.vault import Vault

FAST = {"t": 1, "m": 1024, "p": 1}
MASTER = "a-long-master-password"
NAME = "vault.pwm"


@pytest.fixture(autouse=True)
def git_env(monkeypatch, tmp_path):
    empty = tmp_path / "gitconfig"
    empty.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k, v in (("NAME", "Tester"), ("EMAIL", "t@example.com")):
        monkeypatch.setenv(f"GIT_AUTHOR_{k}", v)
        monkeypatch.setenv(f"GIT_COMMITTER_{k}", v)


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def remote(tmp_path):
    r = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(r))
    return r


def clone(tmp_path, remote, name):
    d = tmp_path / name
    git(tmp_path, "clone", "-q", str(remote), str(d))
    git(d, "checkout", "-q", "-B", "main")
    return d


@pytest.fixture
def a(tmp_path, remote):
    return clone(tmp_path, remote, "A")


@pytest.fixture
def b(tmp_path, remote):
    return clone(tmp_path, remote, "B")


def commits(repo):
    p = subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=repo, capture_output=True, text=True)
    return int(p.stdout) if p.returncode == 0 else 0


def remote_commits(remote):
    p = subprocess.run(["git", "--git-dir", str(remote), "rev-list", "--count", "main"],
                       capture_output=True, text=True)
    return int(p.stdout) if p.returncode == 0 else 0


# ---- preconditions --------------------------------------------------------

def test_not_a_git_repository(tmp_path):
    (tmp_path / NAME).write_bytes(b"x")
    with pytest.raises(SyncError, match="not a git repository"):
        sync(tmp_path / NAME)


def test_missing_vault_file(a):
    with pytest.raises(SyncError, match="not found"):
        sync(a / NAME)


def test_git_not_installed(a, monkeypatch):
    (a / NAME).write_bytes(b"x")
    monkeypatch.setenv("PATH", "")
    with pytest.raises(SyncError, match="not installed"):
        sync(a / NAME)


# ---- commit behaviour -----------------------------------------------------

def test_commit_and_push_first_time(a, remote):
    (a / NAME).write_bytes(b"v1")
    r = sync(a / NAME)
    assert (r.committed, r.pulled, r.pushed) == (True, False, True)
    assert remote_commits(remote) == 1


def test_unchanged_vault_makes_no_new_commit(a, remote):
    (a / NAME).write_bytes(b"v1")
    sync(a / NAME)
    r = sync(a / NAME)
    assert (r.committed, r.pulled, r.pushed) == (False, False, False)
    assert r.message == "Already up to date."
    assert commits(a) == 1 and remote_commits(remote) == 1


def test_later_change_is_committed_and_pushed(a, remote):
    (a / NAME).write_bytes(b"v1")
    sync(a / NAME)
    (a / NAME).write_bytes(b"v2")
    r = sync(a / NAME)
    assert (r.committed, r.pushed) == (True, True)
    assert commits(a) == 2 and remote_commits(remote) == 2


def test_only_the_vault_file_is_committed(a):
    (a / NAME).write_bytes(b"v1")
    (a / "notes.txt").write_text("unrelated")
    (a / (NAME + ".tmp")).write_bytes(b"leftover")
    sync(a / NAME)
    assert git(a, "show", "--name-only", "--format=", "HEAD").split() == [NAME]
    status = git(a, "status", "--porcelain")
    assert "?? notes.txt" in status and "?? vault.pwm.tmp" in status


def test_previously_staged_unrelated_files_are_not_committed(a):
    (a / NAME).write_bytes(b"v1")
    (a / "other.txt").write_text("staged by the user")
    git(a, "add", "other.txt")
    sync(a / NAME)
    assert git(a, "show", "--name-only", "--format=", "HEAD").split() == [NAME]


def test_no_remote_only_commits_locally(tmp_path):
    repo = tmp_path / "solo"
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    (repo / NAME).write_bytes(b"v1")
    r = sync(repo / NAME)
    assert (r.committed, r.pulled, r.pushed) == (True, False, False)
    assert "no remote" in r.message
    assert commits(repo) == 1
    assert sync(repo / NAME).committed is False


# ---- pull / push / conflict ----------------------------------------------

def test_pulls_remote_changes(a, b):
    (a / NAME).write_bytes(b"v1")
    sync(a / NAME)
    git(b, "pull", "-q", "origin", "main")
    (b / NAME).write_bytes(b"v2 from B")
    sync(b / NAME)
    r = sync(a / NAME)
    assert (r.committed, r.pulled, r.pushed) == (False, True, False)
    assert (a / NAME).read_bytes() == b"v2 from B"


def test_local_changes_pushed_when_remote_unchanged(a, b, remote):
    (a / NAME).write_bytes(b"v1")
    sync(a / NAME)
    git(b, "pull", "-q", "origin", "main")
    (b / NAME).write_bytes(b"v2")
    r = sync(b / NAME)
    assert r.pushed and not r.pulled
    assert remote_commits(remote) == 2


def test_divergence_raises_conflict_and_overwrites_nothing(a, b, remote):
    (a / NAME).write_bytes(b"v1")
    sync(a / NAME)
    git(b, "pull", "-q", "origin", "main")
    (b / NAME).write_bytes(b"B's change")
    sync(b / NAME)
    (a / NAME).write_bytes(b"A's change")
    with pytest.raises(SyncConflict):
        sync(a / NAME)
    assert (a / NAME).read_bytes() == b"A's change"  # local copy intact
    assert git(a, "show", "HEAD:" + NAME) == "A's change"  # and committed locally
    assert remote_commits(remote) == 2  # remote untouched by A


def test_unreachable_remote_raises_but_keeps_local_commit(a):
    (a / NAME).write_bytes(b"v1")
    git(a, "remote", "set-url", "origin", str(a.parent / "does-not-exist.git"))
    with pytest.raises(SyncError, match="fetch"):
        sync(a / NAME)
    assert commits(a) == 1


# ---- end to end with a real vault ----------------------------------------

def test_two_devices_share_a_vault(a, b):
    v = Vault.create(a / NAME, MASTER, FAST)
    v.add("example.com", "alice", "pw1")
    sync(a / NAME)

    git(b, "pull", "-q", "origin", "main")
    vb = Vault.open(b / NAME, MASTER, FAST)
    assert vb.get("example.com", "alice").password == "pw1"
    vb.add("other.org", "bob", "pw2")
    sync(b / NAME)

    assert sync(a / NAME).pulled
    v.reload()
    assert [e.site for e in v.entries()] == ["example.com", "other.org"]


def test_repo_content_is_ciphertext_only(a, remote):
    v = Vault.create(a / NAME, MASTER, FAST)
    v.add("visible-site.example", "visible-user", "s3cret-marker")
    sync(a / NAME)
    blob = subprocess.run(["git", "--git-dir", str(remote), "show", "main:" + NAME],
                          capture_output=True).stdout
    for marker in (b"visible-site", b"visible-user", b"s3cret-marker"):
        assert marker not in blob


# ---- Vault.reload ---------------------------------------------------------

def test_reload_picks_up_external_changes(tmp_path):
    p = tmp_path / NAME
    v1 = Vault.create(p, MASTER, FAST)
    v2 = Vault.open(p, MASTER, FAST)
    v2.add("a.com", "u", "pw")
    assert v1.entries() == []
    v1.reload()
    assert [e.site for e in v1.entries()] == ["a.com"]


def test_reload_failure_leaves_memory_unchanged(tmp_path):
    p = tmp_path / NAME
    v = Vault.create(p, MASTER, FAST)
    v.add("a.com", "u", "pw")
    Vault.open(p, MASTER, FAST).change_master_password("another-master-pass")
    with pytest.raises(DecryptionError):
        v.reload()
    assert v.get("a.com", "u").password == "pw"
