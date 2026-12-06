"""hiro.state.nia_tiers：同一次尝试幂等、异常数据保护。"""

from __future__ import annotations

import json

from hiro.state import idol_locks, nia_tiers

import pytest


@pytest.fixture(autouse=True)
def _account(monkeypatch):
    monkeypatch.setattr(idol_locks, "current_account", lambda home=None: "ZXCV9012")


def _rows(tmp_path):
    data = json.loads(nia_tiers.path(tmp_path).read_text(encoding="utf-8"))
    return data["ZXCV9012|produce-004|mid1"]


def test_same_attempt_recorded_once(tmp_path):
    """续跑 / 新进程在同一失败页再调一次：同档位、结果、分数、名次且 10 分钟内，只记一次。"""
    assert nia_tiers.record("produce-004", "mid1", 3, False, score=1000, rank=2, home=tmp_path, now=1000.0)
    assert not nia_tiers.record("produce-004", "mid1", 3, False, score=1000, rank=2, home=tmp_path, now=1100.0)
    assert len(_rows(tmp_path)) == 1


def test_real_retry_with_other_score_recorded_twice(tmp_path):
    assert nia_tiers.record("produce-004", "mid1", 3, False, score=1000, rank=2, home=tmp_path, now=1000.0)
    assert nia_tiers.record("produce-004", "mid1", 3, False, score=1500, rank=2, home=tmp_path, now=1100.0)
    assert len(_rows(tmp_path)) == 2
    assert nia_tiers.failing("produce-004", "mid1", home=tmp_path, now=1200.0) == {3}


def test_same_values_after_window_recorded_again(tmp_path):
    assert nia_tiers.record("produce-004", "mid1", 3, False, score=1000, rank=2, home=tmp_path, now=1000.0)
    assert nia_tiers.record("produce-004", "mid1", 3, False, score=1000, rank=2, home=tmp_path, now=1000.0 + 601)
    assert len(_rows(tmp_path)) == 2


def test_no_score_no_rank_not_deduped(tmp_path):
    """分数名次都没读到时没法判断是不是同一次，不去重（宁可多记，不吞真的再挑戦）。"""
    assert nia_tiers.record("produce-004", "mid1", 3, False, home=tmp_path, now=1000.0)
    assert nia_tiers.record("produce-004", "mid1", 3, False, home=tmp_path, now=1010.0)
    assert len(_rows(tmp_path)) == 2


def test_corrupt_data_is_tolerated(tmp_path):
    k = "ZXCV9012|produce-004|mid1"
    nia_tiers.path(tmp_path).write_text(
        json.dumps({k: [{"n": "x", "ok": False, "t": 1000.0}, {"n": 3, "ok": False, "t": "bad"}, "oops", None,
                        {"n": 3, "ok": False, "t": 1000.0}]}),
        encoding="utf-8",
    )  # fmt: skip
    assert nia_tiers.failing("produce-004", "mid1", home=tmp_path, now=1100.0) == set()  # 不抛
    assert nia_tiers.record("produce-004", "mid1", 2, False, home=tmp_path, now=1100.0)  # 不抛，坏行丢掉
    assert all(isinstance(r, dict) for r in _rows(tmp_path))
    nia_tiers.path(tmp_path).write_text(json.dumps({k: "not a list"}), encoding="utf-8")
    assert nia_tiers.failing("produce-004", "mid1", home=tmp_path, now=1100.0) == set()
    assert nia_tiers.record("produce-004", "mid1", 2, False, home=tmp_path, now=1100.0)
    assert len(_rows(tmp_path)) == 1
