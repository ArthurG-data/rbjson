import copy
import functools
import gzip
import hashlib
import json
import os
import shutil
import subprocess

import pytest

import build
import rbjson
import release_schema
import uuids

META = {"version": "1.0.0", "date": "2026-11-27"}
SCHEMAS = ["AllSets.schema.json", "AllOracles.schema.json", "AllCards.schema.json", "AllPrintings.schema.json",
           "AllProducts.schema.json", "Legality.schema.json", "AllUuids.schema.json"]
JSON_ASSETS = sorted(["AllSets.json", "AllOracles.json", "AllCards.json", "AllPrintings.json", "AllProducts.json",
                      "Legality.json", "AllUuids.json", "Uuids.json", *SCHEMAS, *release_schema.SHARED_FILES])


@functools.cache
def _built() -> dict[str, dict]:
    return build.outputs(rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed(), uuids.load(), META)


def outputs() -> dict[str, dict]:
    """The documents of a build of the committed data. A copy, for a test to change."""
    return copy.deepcopy(_built())


def test_a_build_writes_every_release_asset(tmp_path):
    build.write(build.assets(outputs()), tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(
        JSON_ASSETS + [f"{name}.gz" for name in JSON_ASSETS] + ["rbjson.sqlite.gz", "SHA256SUMS"])
    assert len(list(tmp_path.iterdir())) == 36


def test_the_four_record_files_carry_contract_version_2_and_the_registries_do_not():
    docs = outputs()
    for name in release_schema.RECORD_FILES:
        assert docs[name]["meta"] == {**META, "contractVersion": 2}
    assert docs["Uuids.json"]["meta"] == {**META, "uuidsVersion": 1}
    assert docs["AllUuids.json"]["meta"] == META
    assert docs["AllOracles.json"]["meta"] == META
    assert docs["Legality.json"]["meta"] == META


def test_the_old_registry_keeps_its_shape_with_exactly_four_kinds_each_of_keys_and_bridges():
    data = outputs()["AllUuids.json"]["data"]
    assert list(data) == ["cards", "printings", "products", "oracles"]
    assert all(set(part) == {"keys", "bridges"} for part in data.values())
    registry = uuids.load()
    assert all(data[k] == {"keys": registry[k]["keys"], "bridges": registry[k]["bridges"]} for k in data)


def test_the_shared_schemas_ship_as_copied():
    assets = build.assets(outputs())
    for name in release_schema.SHARED_FILES:
        assert assets[name] == (release_schema.SHARED / name).read_bytes()


def test_a_gzip_copy_holds_the_same_bytes_and_no_time_or_file_name():
    assets = build.assets(outputs())
    for name in JSON_ASSETS:
        packed = assets[f"{name}.gz"]
        assert gzip.decompress(packed) == assets[name]
        assert packed[4:8] == bytes(4) and not packed[3] & 0x08  # MTIME 0, and no FNAME flag


def test_assets_are_the_same_bytes_every_time():
    assert build.assets(outputs()) == build.assets(outputs())


def test_sha256sums_lists_every_other_asset_and_checks(tmp_path):
    build.write(build.assets(outputs()), tmp_path)
    lines = (tmp_path / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    sums = dict(reversed(line.split("  ", 1)) for line in lines)
    assert sorted(sums) == sorted(p.name for p in tmp_path.iterdir() if p.name != "SHA256SUMS")
    assert all(hashlib.sha256((tmp_path / name).read_bytes()).hexdigest() == digest for name, digest in sums.items())
    if shutil.which("sha256sum"):
        subprocess.run(["sha256sum", "--check", "--quiet", "SHA256SUMS"], cwd=tmp_path, check=True)


def test_a_build_of_data_that_breaks_a_record_schema_writes_nothing():
    sets, files, sealed = rbjson.load_sets(), copy.deepcopy(rbjson.load_cards()), rbjson.load_sealed()
    files["OGN"]["cards"][0]["printings"][0]["uuid"] = "00000000-0000-0000-0000-000000000000"
    with pytest.raises(build.Invalid, match="data/uuids.json gives"):
        build.outputs(sets, files, sealed, uuids.load(), META)


def git_commit(repo, path, when):
    """Commit a change to path, with committer date when and an author date that is never the answer."""
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(when, encoding="utf-8")
    env = {**os.environ, "GIT_COMMITTER_DATE": when, "GIT_AUTHOR_DATE": "2020-01-01T12:00:00+00:00"}
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", when],
                   env=env, check=True)


def git_repo(path):
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


def test_meta_date_is_the_utc_day_of_the_last_commit_that_changed_the_data(tmp_path):
    repo = git_repo(tmp_path)
    git_commit(repo, "data/cards/OGN.json", "2026-03-01T22:30:00-05:00")  # 03:30 on 2 March in UTC
    git_commit(repo, "tools/build.py", "2026-03-05T12:00:00+00:00")  # code only: the date stays
    assert build.data_date(repo) == "2026-03-02"
    git_commit(repo, "sets/sets.json", "2026-03-06T12:00:00+00:00")
    assert build.data_date(repo) == "2026-03-06"


def test_meta_date_refuses_a_history_without_a_data_commit(tmp_path):
    repo = git_repo(tmp_path)
    git_commit(repo, "tools/build.py", "2026-03-05T12:00:00+00:00")
    with pytest.raises(build.Invalid, match="no commit changed sets/ or data/"):
        build.data_date(repo)


def test_meta_date_refuses_a_shallow_clone(tmp_path):
    origin = git_repo(tmp_path / "origin")
    git_commit(origin, "data/cards/OGN.json", "2026-03-01T12:00:00+00:00")
    git_commit(origin, "tools/build.py", "2026-03-05T12:00:00+00:00")
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", "--depth=1", f"file://{origin}", str(clone)], check=True)
    with pytest.raises(build.Invalid, match="shallow"):
        build.data_date(clone)


def test_the_date_flag_overrides_git_and_the_files_are_the_documents_written(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "DIST", tmp_path)
    monkeypatch.setattr("sys.argv", ["build.py", "--version", "0.0.0-test", "--date", "2026-11-27"])
    build.main()
    doc = json.loads((tmp_path / "AllSets.json").read_text(encoding="utf-8"))
    assert doc["meta"]["version"] == "0.0.0-test"
    assert doc["meta"]["date"] == "2026-11-27"
    assert doc["meta"]["contractVersion"] == 2
    assert "sources" in doc["meta"] and "riot-gallery-en-us" in doc["meta"]["sources"]
