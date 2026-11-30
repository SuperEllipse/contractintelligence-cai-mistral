import subprocess
from unittest.mock import Mock

import pytest

from scripts import check_connectivity


def test_data_lake_runs_hdfs_lifecycle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "CONTRACTS_RAW_PATH",
        "s3a://go01-demo/contracts-demo/raw/",
    )
    run = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
    monkeypatch.setattr(check_connectivity.subprocess, "run", run)

    detail = check_connectivity._data_lake()

    commands = [call.args[0] for call in run.call_args_list]
    assert commands[0] == [
        "hdfs",
        "dfs",
        "-mkdir",
        "-p",
        "s3a://go01-demo/contracts-demo/raw/",
    ]
    assert commands[1][:4] == ["hdfs", "dfs", "-put", "-f"]
    target = commands[1][-1]
    assert target.startswith(
        "s3a://go01-demo/contracts-demo/raw/.connectivity-"
    )
    assert commands[2] == ["hdfs", "dfs", "-ls", target]
    assert commands[3] == ["hdfs", "dfs", "-rm", "-f", target]
    assert all(
        call.kwargs
        == {
            "check": True,
            "capture_output": True,
            "text": True,
            "timeout": 120,
        }
        for call in run.call_args_list
    )
    assert detail == "mkdir, put, ls, and rm"


def test_hdfs_missing_has_spark_add_on_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        check_connectivity.subprocess,
        "run",
        Mock(side_effect=FileNotFoundError),
    )

    with pytest.raises(RuntimeError, match="Spark add-on"):
        check_connectivity._hdfs_dfs("-ls", "s3a://bucket/path/")


def test_hdfs_permission_denied_has_ranger_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = subprocess.CalledProcessError(
        1,
        ["hdfs", "dfs", "-ls", "s3a://bucket/path/"],
        stderr="Permission denied: user=test",
    )
    monkeypatch.setattr(
        check_connectivity.subprocess,
        "run",
        Mock(side_effect=error),
    )

    with pytest.raises(RuntimeError, match="Ranger/IDBroker grant"):
        check_connectivity._hdfs_dfs("-ls", "s3a://bucket/path/")
