"""A gauge service that cannot be reached falls back to the copy on disk, and only then."""
import json
import os
import time

import pytest
import requests

from vailsnow.obs import snotel


class _Resp:
    def __init__(self, status, text="[]"):
        self.status_code, self.text = status, text

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code), response=self)


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(snotel.time, "sleep", lambda s: None)


def _down(*a, **k):
    raise requests.ConnectTimeout("Connection to wcc.sc.egov.usda.gov timed out")


def test_unreachable_service_uses_old_copy(tmp_path, monkeypatch, capsys):
    path = tmp_path / "daily_start_current.json"
    path.write_text(json.dumps([{"old": True}]))
    old = time.time() - 2 * 3600
    os.utime(path, (old, old))
    calls = []
    monkeypatch.setattr(snotel.requests, "get", lambda *a, **k: calls.append(k) or _down())
    assert snotel._fetch("842:CO:SNTL", "2026-10-01", "2026-12-03", path, max_age_h=0.5) == [{"old": True}]
    assert len(calls) == 2                                   # retried once, then the copy on disk is used
    assert calls[0]["timeout"] == (snotel.CONNECT_TIMEOUT_S, snotel.FALLBACK_READ_TIMEOUT_S)
    assert "copy on disk" in capsys.readouterr().err


def test_unreachable_service_with_nothing_on_disk_still_fails(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(snotel.requests, "get", lambda *a, **k: calls.append(k) or _down())
    with pytest.raises(requests.ConnectTimeout):
        snotel._fetch("842:CO:SNTL", "2026-10-01", "2026-12-03", tmp_path / "x.json", max_age_h=0.5)
    assert len(calls) == 4 and calls[0]["timeout"] == (snotel.CONNECT_TIMEOUT_S, 180)


def test_read_timeout_uses_old_copy(tmp_path, monkeypatch):
    path = tmp_path / "x.json"
    path.write_text('[{"old": true}]')
    os.utime(path, (0, 0))

    def slow(*a, **k):
        raise requests.ReadTimeout("Read timed out")
    monkeypatch.setattr(snotel.requests, "get", slow)
    assert snotel._fetch("842:CO:SNTL", "2026-10-01", "2026-12-04", path, max_age_h=0.5) == [{"old": True}]


def test_recovers_after_a_timeout(tmp_path, monkeypatch):
    answers = iter([_down, lambda *a, **k: _Resp(500), lambda *a, **k: _Resp(200, '[{"new": true}]')])
    monkeypatch.setattr(snotel.requests, "get", lambda *a, **k: next(answers)(*a, **k))
    path = tmp_path / "x.json"
    assert snotel._fetch("842:CO:SNTL", "2026-10-01", "2026-12-03", path, max_age_h=0.5) == [{"new": True}]


def test_bad_request_is_not_hidden_by_old_copy(tmp_path, monkeypatch):
    path = tmp_path / "x.json"
    path.write_text("[]")
    os.utime(path, (0, 0))
    monkeypatch.setattr(snotel.requests, "get", lambda *a, **k: _Resp(400))
    with pytest.raises(requests.HTTPError):
        snotel._fetch("842:CO:SNTL", "2026-10-01", "2026-12-03", path, max_age_h=0.5)
