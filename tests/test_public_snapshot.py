"""The public package has no provider, runtime store or executable backend."""
import json
import re
from xml.etree import ElementTree

import pytest

from scripts import public_snapshot as release

SITE = release.SITE


def dataset():
    source = (SITE/"snapshot.js").read_text()
    return json.loads(source.removeprefix("const SNAPSHOT = ").removesuffix(";\n"))


def test_package_and_authorized_reproduction():
    release.verify_tree()


@pytest.mark.parametrize("case,n,failures,alternatives", [
    ("delivery",384,271,6), ("inventory",96,68,3), ("workshop",9,6,19)])
def test_snapshot_accounting(case,n,failures,alternatives):
    d = dataset()[case]
    assert len({tuple(row[0]) for row in d["rows"]}) == len(d["rows"]) == n
    assert sum(min(row[2]) < 0 for row in d["rows"]) == failures
    assert len(d["policies"]) == alternatives
    for a in d["policies"]:
        assert a["repaired"] + a["remaining"] == failures
        assert 0 <= a["introduced"] <= n - failures
    for t in d["breaks"]:
        i = d["axes"].index(t["variable"])
        k = list(d["rules"]).index(t["requirement"])
        for side in ("passing","failing"):
            values = d["rows"][0][0].copy()
            values[i] = float(t[side])
            row, = (r for r in d["rows"] if r[0] == values)
            assert (row[2][k] >= 0) == (side == "passing")


def test_witness():
    rows = dataset()["delivery"]["rows"]
    for aov,orders,margin in [(1000,14000,160000),(989.96,14000,124860),
                              (1000,13334,33460),(989.96,13334,-8.34)]:
        r, = (r for r in rows if r[0] == [aov,60,orders,0.25])
        assert r[2][0] == margin and min(r[2][1:]) >= 0


def test_static_boundary():
    html = (SITE/"index.html").read_text()
    assert "connect-src 'none'" in html and "form-action 'none'" in html
    assert set(re.findall(r'(?:src|href)="([^"#]+)"',html)) == {
        "mark.svg", "lab.css", "snapshot.js", "demo.js"}
    js = (SITE/"demo.js").read_text()
    assert not re.search(r'innerHTML|outerHTML|insertAdjacentHTML|document.write|\b(?:eval|Function|fetch|WebSocket|XMLHttpRequest|sendBeacon|localStorage|sessionStorage)\b',js)
    for asset in ("chain.svg","mark.svg"):
        for element in ElementTree.parse(SITE/asset).iter():
            assert element.tag.split("}")[-1] not in ("script","foreignObject","image")
            for key,val in element.attrib.items():
                assert not key.startswith("on")
                if key.endswith("href"):
                    assert val.startswith("#")
    for name in release.ALLOW:
        source = (SITE/name).read_text()
        assert not re.search(r'(?i)https?://(?!www\.w3\.org/)|@import|/Users/|/home/|\.sqlite|\.env|api[_-]?key|reviewer_id|authorization_ref|access_token|AIza[\w-]{24,}',source)


def test_unlisted_path_blocked(tmp_path,monkeypatch):
    monkeypatch.setattr(release,"SITE",tmp_path)
    for name in release.ALLOW | {".env"}:
        (tmp_path/name).touch()
    with pytest.raises(ValueError,match="unexpected path"):
        release.verify_tree()
