import urllib.error

import net
import validate


class _Answer:
    def close(self):
        pass


def _urlopen(answers, calls):
    def fake(req, timeout):
        calls.append(req.full_url)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return _Answer()
    return fake


def _http(code):
    return urllib.error.HTTPError("https://x", code, "err", {}, None)


def test_a_5xx_is_retried_and_a_later_answer_passes(monkeypatch):
    calls = []
    monkeypatch.setattr(net.urllib.request, "urlopen", _urlopen([_http(502), _http(503), "ok"], calls))
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    assert net.head_status("https://x/a.png") is None
    assert len(calls) == 3


def test_a_4xx_is_final_without_a_retry(monkeypatch):
    calls = []
    monkeypatch.setattr(net.urllib.request, "urlopen", _urlopen([_http(404)], calls))
    assert net.head_status("https://x/a.png") == 404
    assert len(calls) == 1


def test_image_errors_names_each_failure():
    printings = {"OGN-001": {"image": "https://r/1.png"}, "OGN-002": {"image": "https://r/2.png"},
                 "OGN-003": {"image": "https://r/3.png"}}
    statuses = {"https://r/1.png": 404, "https://r/2.png": None, "https://r/3.png": 0}
    assert validate.image_errors(printings, head=statuses.get) == [
        "printing OGN-001: image answers 404", "printing OGN-003: image answers nothing"]


def test_online_errors_reports_gone_and_missing_entries(monkeypatch):
    sets = [{"id": "OGN"}]
    files = {"OGN": {"cards": [{"number": "OGN-001", "name": "x", "printings": [
        {"id": "OGN-001", "collectorNumber": 1, "rarity": "common", "image": "https://r/1.png", "source": "riot-gallery",
         "identifiers": {"galleryId": "ogn-001-298", "publicCode": "OGN-001/298"}}]}]}}
    monkeypatch.setattr(validate.gallery, "fetch", lambda locale: {"cards": {"items": [{"id": "ogn-002-298"}]}})
    assert validate.online_errors(sets, files) == [
        "printing OGN-001: gallery entry ogn-001-298 is gone",
        "gallery entry ogn-002-298 is not in the data: run tools/import_gallery.py"]


def test_set_art_errors_names_a_missing_key_art_and_logo():
    art = {"url": "https://cdn/ogn.jpg", "source": "https://s/ogn", "size": [1920, 1080]}
    sets = [{"id": "OGN", "releases": [{"language": "en", "keyArt": art, "logo": {"url": "https://cdn/logo.png", "source": "https://s"}}]},
            {"id": "SFD", "releases": [{"language": "en", "keyArt": {**art, "url": "https://cdn/sfd.jpg"}}]},
            {"id": "OGS", "releases": [{"language": "en"}]}]
    statuses = {"https://cdn/ogn.jpg": 404, "https://cdn/logo.png": 0, "https://cdn/sfd.jpg": None}
    assert validate.set_art_errors(sets, head=statuses.get) == [
        "set OGN key art: answers 404", "set OGN logo: answers nothing"]


def test_online_errors_fetches_the_korean_gallery_for_korean_printings(monkeypatch):
    def printing(pid, **extra):
        return {"id": pid, "collectorNumber": 1, "rarity": "common", "image": "https://r/1.png", "source": "riot-gallery",
                "identifiers": {"galleryId": "ogn-001-298", "publicCode": "OGN-001/298"}, **extra}
    files = {"OGN": {"cards": [{"number": "OGN-001", "name": "x", "printings": [
        printing("OGN-001"), printing("OGN-001~ko", language="ko")]}]}}
    english = {"id": "ogn-001-298", "cardImage": {"url": "https://r/1.png"}}
    pages = {"en-us": [english, {"id": "ogn-002-298", "cardImage": {"url": "https://r/2.png"}}],
             "ko-kr": [{"id": "ogn-002-298", "cardImage": {"url": "https://r/ko-2.png"}}]}
    monkeypatch.setattr(validate.gallery, "fetch", lambda locale: {"cards": {"items": pages[locale]}})
    monkeypatch.setattr(validate, "product_errors", lambda *a: [])
    monkeypatch.setattr(validate, "set_art_errors", lambda *a: [])
    assert validate.online_errors([{"id": "OGN"}], files) == [
        "gallery entry ogn-002-298 is not in the data: run tools/import_gallery.py",
        "printing OGN-001~ko: ko gallery entry ogn-001-298 is gone",
        "ko gallery entry ogn-002-298 is not in the data: run tools/import_gallery.py"]


def _committed():
    import rbjson
    import uuids
    return rbjson.load_sets(), rbjson.load_cards(), rbjson.load_sealed(), uuids.load()


def test_the_committed_data_passes_every_offline_check_a_release_would_make():
    sets, files, sealed, registry = _committed()
    assert validate.offline_errors(sets, files, sealed, registry, registry) == []


def test_validate_names_a_set_without_its_uuid_and_a_uuid_registry_that_no_longer_describes_the_records():
    import copy
    sets, files, sealed, registry = _committed()
    no_uuid = copy.deepcopy(sets)
    del no_uuid[0]["uuid"]
    assert any(e.startswith(f"set {no_uuid[0]['id']} has no uuid") for e in
               validate.offline_errors(no_uuid, files, sealed, registry))
    # a registry that holds the UUID, and a Uuids.json that has lost it: the build check catches it before a release does
    flat_errors = validate.release_errors(sets, files, sealed, {**registry, "sets": {"keys": {}, "bridges": {}, "successors": {}}})
    assert any("is not in Uuids.json under sets" in e for e in flat_errors)


def test_validate_checks_history_even_when_a_uuid_is_missing():
    import copy
    sets, files, sealed, registry = _committed()
    before = copy.deepcopy(registry)
    before["sets"]["keys"]["id:ZZZ"] = "00000000-0000-0000-0000-000000000000"
    found = validate.offline_errors(sets, files, sealed, registry, before)
    assert found == ["set id:ZZZ: its uuid 00000000-0000-0000-0000-000000000000 was dropped from data/uuids.json"]


def test_online_errors_retries_transient_gallery_omissions_before_failing(monkeypatch):
    def printing(pid, gid, **extra):
        return {"id": pid, "collectorNumber": 1, "rarity": "common", "image": "https://r/1.png", "source": "riot-gallery",
                "identifiers": {"galleryId": gid, "publicCode": "OGN-001/298"}, **extra}

    files = {"OGN": {"cards": [{"number": "OGN-001", "name": "x", "printings": [
        printing("OGN-001", "ogn-001-298"), printing("OGN-001~ko", "ogn-001-298", language="ko")]}]}}
    en = [{"id": "ogn-001-298", "cardImage": {"url": "https://r/1.png"}}]
    ko_reads = [[], [{"id": "ogn-001-298", "cardImage": {"url": "https://r/ko-1.png"}}]]
    ko_calls = 0

    def fake_fetch(locale):
        nonlocal ko_calls
        if locale == "en-us":
            return {"cards": {"items": en}}
        idx = min(ko_calls, len(ko_reads) - 1)
        ko_calls += 1
        return {"cards": {"items": ko_reads[idx]}}

    monkeypatch.setattr(validate.gallery, "fetch", fake_fetch)
    monkeypatch.setattr(validate, "product_errors", lambda *a: [])
    monkeypatch.setattr(validate, "cardmarket_errors", lambda *a: [])
    monkeypatch.setattr(validate, "set_art_errors", lambda *a: [])
    sleeps = []
    assert validate.online_errors([{"id": "OGN"}], files, retries=2, retry_delay=1.0, sleep=sleeps.append) == []
    assert ko_calls == 2 and sleeps == [1.0]
