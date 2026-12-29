"""Unit tests for scripts/bump_llvm.py."""
import hashlib
import io
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import bump_llvm

PAYLOAD = b"llvm-project src " * 128
SEED = "llvmorg-23.1.3\n" + "0" * 64 + "\n"
PYPROJECT = 'cmake.version = ">=3.26"\nversion = "23.1.3.post1"\nminimum-version = "x"\n'


def make_release(tag: str, payload: bytes, size: int | None = None) -> dict:
    return {
        "tag_name": tag,
        "assets": [
            {
                "name": f"llvm-project-{tag.removeprefix('llvmorg-')}.src.tar.xz",
                "size": len(payload) if size is None else size,
                "browser_download_url": f"https://example.invalid/{tag}/src.tar.xz",
            }
        ],
    }


def no_download(url: str, timeout: int = 120) -> bytes:
    raise AssertionError("fetch_url must not run here")


def test_newer_tag_rewrites_both_files(tmp_path, monkeypatch):
    vfile = tmp_path / "llvm-version.txt"
    vfile.write_text(SEED)
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(PYPROJECT)
    rj = tmp_path / "releases.json"
    rj.write_text(json.dumps(make_release("llvmorg-23.1.4", PAYLOAD)))
    monkeypatch.setattr(bump_llvm, "fetch_url", lambda url, timeout=120: PAYLOAD)
    rc = bump_llvm.main([str(vfile), "--releases-json", str(rj)])
    assert rc == 0
    want = "llvmorg-23.1.4\n" + hashlib.sha256(PAYLOAD).hexdigest() + "\n"
    assert vfile.read_text() == want
    assert pyproject.read_text() == PYPROJECT.replace("23.1.3.post1", "23.1.4")


def test_missing_version_line_raises_and_writes_nothing(tmp_path, monkeypatch):
    vfile = tmp_path / "llvm-version.txt"
    vfile.write_text(SEED)
    (tmp_path / "pyproject.toml").write_text("[project]\n")
    rj = tmp_path / "releases.json"
    rj.write_text(json.dumps(make_release("llvmorg-23.1.4", PAYLOAD)))
    monkeypatch.setattr(bump_llvm, "fetch_url", lambda url, timeout=120: PAYLOAD)
    with pytest.raises(ValueError, match="version line"):
        bump_llvm.main([str(vfile), "--releases-json", str(rj)])
    assert vfile.read_text() == SEED


def test_the_package_version_matches_the_llvm_pin():
    tag, _ = bump_llvm.read_version(ROOT / "llvm-version.txt")
    text = (ROOT / "pyproject.toml").read_text()
    version = re.search(r'^version = "(.*)"$', text, flags=re.M).group(1)
    assert re.sub(r"\.post\d+$", "", version) == tag.removeprefix("llvmorg-")


def test_same_tag_is_noop(tmp_path, monkeypatch):
    vfile = tmp_path / "llvm-version.txt"
    vfile.write_text(SEED)
    rj = tmp_path / "releases.json"
    rj.write_text(json.dumps(make_release("llvmorg-23.1.3", PAYLOAD)))
    monkeypatch.setattr(bump_llvm, "fetch_url", no_download)
    rc = bump_llvm.main([str(vfile), "--releases-json", str(rj)])
    assert rc == 0
    assert vfile.read_bytes() == SEED.encode()


def test_rc_tag_is_ignored(tmp_path, monkeypatch):
    vfile = tmp_path / "llvm-version.txt"
    vfile.write_text(SEED)
    rj = tmp_path / "releases.json"
    rj.write_text(json.dumps(make_release("llvmorg-24.0.0-rc1", PAYLOAD)))
    monkeypatch.setattr(bump_llvm, "fetch_url", no_download)
    rc = bump_llvm.main([str(vfile), "--releases-json", str(rj)])
    assert rc == 0
    assert vfile.read_bytes() == SEED.encode()


def test_size_mismatch_raises_and_writes_nothing(tmp_path, monkeypatch):
    vfile = tmp_path / "llvm-version.txt"
    vfile.write_text(SEED)
    rj = tmp_path / "releases.json"
    rj.write_text(json.dumps(make_release("llvmorg-23.1.4", PAYLOAD,
                                          size=len(PAYLOAD) + 8)))
    monkeypatch.setattr(bump_llvm, "fetch_url", lambda url, timeout=120: PAYLOAD)
    with pytest.raises(ValueError, match="size"):
        bump_llvm.main([str(vfile), "--releases-json", str(rj)])
    assert vfile.read_bytes() == SEED.encode()


def test_token_goes_to_the_api_host_only(monkeypatch):
    seen = []

    def urlopen(req, timeout):
        seen.append(req.get_header("Authorization"))
        return io.BytesIO(b"x")

    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setattr(bump_llvm.urllib.request, "urlopen", urlopen)
    bump_llvm.fetch_url(bump_llvm.API_URL)
    bump_llvm.fetch_url("https://github.com/llvm/llvm-project/releases/download/x")
    assert seen == ["Bearer t", None]
