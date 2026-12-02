from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tools.capability_pack import consumer
from tools.capability_pack.consumer import ConsumerSyncError, prepare_consumer


def _repository(tmp_path: Path) -> Path:
    repository = tmp_path / "repository"
    repository.mkdir()
    (repository / "apm.yml").write_text(
        yaml.safe_dump(
            {
                "dependencies": {
                    "apm": [
                        {
                            "git": "kzarzycki/agent-skills/engineering",
                            "ref": "engineering-v0.2.0",
                        }
                    ]
                }
            },
            sort_keys=False,
        )
    )
    (repository / "apm.lock.yaml").write_text(
        yaml.safe_dump(
            {
                "dependencies": [
                    {
                        "name": "engineering",
                        "version": "0.2.0",
                        "resolved_commit": "1" * 40,
                        "resolved_ref": "engineering-v0.2.0",
                        "resolved_tag": "engineering-v0.2.0",
                    }
                ]
            }
        )
    )
    return repository


def _git_outputs(monkeypatch, source_commit: str = "2" * 40) -> None:
    def output(*arguments, cwd=None):
        if arguments[1] == "rev-parse":
            return source_commit
        if arguments[1] == "show":
            return "name: engineering\nversion: 0.3.0\n"
        raise AssertionError(arguments)

    monkeypatch.setattr(consumer, "_output", output)


def test_active_target_names_accepts_apm_026_shape() -> None:
    assert consumer._active_target_names(
        [
            {"target": "claude", "status": "active"},
            {"target": "codex", "status": "active"},
            {"target": "cursor", "status": "inactive"},
        ]
    ) == {"claude", "codex"}


def test_lock_identity_accepts_apm_026_without_resolved_tag() -> None:
    dependency = {
        "resolved_ref": "engineering-v0.3.0",
        "resolved_commit": "2" * 40,
        "version": "0.3.0",
    }
    consumer._validate_lock_identity(dependency, "engineering-v0.3.0", "2" * 40)


def test_lock_identity_rejects_inconsistent_optional_resolved_tag() -> None:
    dependency = {
        "resolved_ref": "engineering-v0.3.0",
        "resolved_tag": "engineering-v0.2.0",
        "resolved_commit": "2" * 40,
        "version": "0.3.0",
    }
    with pytest.raises(ConsumerSyncError, match="resolved_tag"):
        consumer._validate_lock_identity(dependency, "engineering-v0.3.0", "2" * 40)


def test_consumer_update_requires_forward_version_and_both_ancestry_guards(
    tmp_path, monkeypatch
) -> None:
    repository = _repository(tmp_path)
    _git_outputs(monkeypatch)
    ancestry = []

    def ancestor(_repository, older, newer):
        ancestry.append((older, newer))
        return True

    monkeypatch.setattr(consumer, "_is_ancestor", ancestor)
    assert prepare_consumer(repository, "engineering-v0.3.0", "2" * 40) == "0.3.0"
    dependency = yaml.safe_load((repository / "apm.yml").read_text())["dependencies"]["apm"][0]
    assert dependency["ref"] == "engineering-v0.3.0"
    assert ancestry == [
        ("2" * 40, "origin/main"),
        ("1" * 40, "2" * 40),
    ]


@pytest.mark.parametrize("failure", ["same_version", "off_main", "not_descendant"])
def test_consumer_rejects_nonforward_release_without_editing_manifest(
    tmp_path, monkeypatch, failure
) -> None:
    repository = _repository(tmp_path)
    before = (repository / "apm.yml").read_bytes()
    _git_outputs(monkeypatch)
    if failure == "same_version":
        (repository / "apm.lock.yaml").write_text(
            (repository / "apm.lock.yaml").read_text().replace("0.2.0", "0.3.0")
        )
        monkeypatch.setattr(consumer, "_is_ancestor", lambda *_: True)
    elif failure == "off_main":
        monkeypatch.setattr(consumer, "_is_ancestor", lambda *_: False)
    else:
        monkeypatch.setattr(
            consumer,
            "_is_ancestor",
            lambda _repository, older, newer: newer == "origin/main",
        )
    with pytest.raises(ConsumerSyncError):
        prepare_consumer(repository, "engineering-v0.3.0", "2" * 40)
    assert (repository / "apm.yml").read_bytes() == before


def test_consumer_update_accepts_a_dev_tag_of_a_newer_version(tmp_path, monkeypatch) -> None:
    repository = _repository(tmp_path)
    _git_outputs(monkeypatch)
    monkeypatch.setattr(consumer, "_is_ancestor", lambda *_: True)
    assert prepare_consumer(repository, "engineering-v0.3.0-dev", "2" * 40) == "0.3.0"
    dependency = yaml.safe_load((repository / "apm.yml").read_text())["dependencies"]["apm"][0]
    assert dependency["ref"] == "engineering-v0.3.0-dev"


def test_a_dev_tag_is_not_newer_than_the_stable_of_its_number(tmp_path, monkeypatch) -> None:
    repository = _repository(tmp_path)
    (repository / "apm.lock.yaml").write_text(
        (repository / "apm.lock.yaml").read_text().replace("0.2.0", "0.3.0")
    )
    _git_outputs(monkeypatch)
    monkeypatch.setattr(consumer, "_is_ancestor", lambda *_: True)
    with pytest.raises(ConsumerSyncError, match="newer"):
        prepare_consumer(repository, "engineering-v0.3.0-dev", "2" * 40)
    # the stable of a number is newer than the pinned -dev of it
    (repository / "apm.lock.yaml").write_text(
        (repository / "apm.lock.yaml")
        .read_text()
        .replace("version: 0.3.0", "version: 0.3.0-dev")
        .replace("resolved_ref: engineering-v0.3.0", "resolved_ref: engineering-v0.3.0-dev")
        .replace("resolved_tag: engineering-v0.3.0", "resolved_tag: engineering-v0.3.0-dev")
    )
    assert prepare_consumer(repository, "engineering-v0.3.0", "2" * 40) == "0.3.0"


@pytest.mark.parametrize(
    "tag", ["engineering-v0.3.0-rc", "engineering-v0.3-dev", "v0.3.0", "engineering-v01.3.0"]
)
def test_consumer_update_refuses_noncanonical_tags(tmp_path, monkeypatch, tag) -> None:
    repository = _repository(tmp_path)
    _git_outputs(monkeypatch)
    with pytest.raises(ConsumerSyncError, match="noncanonical"):
        prepare_consumer(repository, tag, "2" * 40)


def test_a_pack_clone_supplies_the_tag_and_ancestry_not_the_consumer(tmp_path, monkeypatch) -> None:
    repository = _repository(tmp_path)
    pack = tmp_path / "pack"
    pack.mkdir()
    seen = []

    def output(*arguments, cwd=None):
        seen.append(cwd)
        return "2" * 40 if arguments[1] == "rev-parse" else "name: engineering\nversion: 0.3.0\n"

    def ancestor(directory, _older, _newer):
        seen.append(directory)
        return True

    monkeypatch.setattr(consumer, "_output", output)
    monkeypatch.setattr(consumer, "_is_ancestor", ancestor)
    prepare_consumer(repository, "engineering-v0.3.0", "2" * 40, pack=pack)
    assert seen and set(seen) == {pack}
    assert yaml.safe_load((repository / "apm.yml").read_text())["dependencies"]["apm"][0][
        "ref"
    ] == ("engineering-v0.3.0")


def test_lock_identity_accepts_both_spellings_of_a_dev_version() -> None:
    dependency = {"resolved_ref": "engineering-v0.3.0-dev", "resolved_commit": "2" * 40}
    for version in ("0.3.0-dev", "0.3.0"):
        consumer._validate_lock_identity(
            {**dependency, "version": version}, "engineering-v0.3.0-dev", "2" * 40
        )
    with pytest.raises(ConsumerSyncError, match="version"):
        consumer._validate_lock_identity(
            {**dependency, "version": "0.3.1"}, "engineering-v0.3.0-dev", "2" * 40
        )


@pytest.mark.parametrize("suffix", ["-dev", "-next"])  # `-next`: the old name of `-dev` (#3334)
def test_a_pinned_dev_whose_lock_records_the_plain_version_still_promotes_to_its_stable(
    tmp_path, monkeypatch, suffix
) -> None:
    repository = _repository(tmp_path)
    lock = yaml.safe_load((repository / "apm.lock.yaml").read_text())
    lock["dependencies"][0].update(version="0.3.0", resolved_ref=f"engineering-v0.3.0{suffix}")
    (repository / "apm.lock.yaml").write_text(yaml.safe_dump(lock))
    _git_outputs(monkeypatch)
    monkeypatch.setattr(consumer, "_is_ancestor", lambda *_: True)
    assert prepare_consumer(repository, "engineering-v0.3.0", "2" * 40) == "0.3.0"
    with pytest.raises(ConsumerSyncError, match="newer"):
        prepare_consumer(repository, "engineering-v0.3.0-dev", "2" * 40)


def test_a_lock_on_an_old_next_tag_moves_to_a_newer_dev_tag(tmp_path, monkeypatch) -> None:
    """#3334: `-dev` replaced `-next`; a consumer locked on a `-next` tag moves on to the `-dev` tags cut after it."""
    repository = _repository(tmp_path)
    lock = yaml.safe_load((repository / "apm.lock.yaml").read_text())
    lock["dependencies"][0].update(version="0.2.0", resolved_ref="engineering-v0.2.0-next")
    (repository / "apm.lock.yaml").write_text(yaml.safe_dump(lock))
    _git_outputs(monkeypatch)
    monkeypatch.setattr(consumer, "_is_ancestor", lambda *_: True)
    assert prepare_consumer(repository, "engineering-v0.3.0-dev", "2" * 40) == "0.3.0"
    consumer._validate_lock_identity(
        {
            "resolved_ref": "engineering-v0.2.0-next",
            "resolved_commit": "1" * 40,
            "version": "0.2.0",
        },
        "engineering-v0.2.0-next",
        "1" * 40,
    )
