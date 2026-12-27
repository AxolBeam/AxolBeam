from triage import classify


def test_review():
    item = dict(number=4, title="[Beta] USB WLAN STOP", body="Short")
    labels, matches = classify(item,[item, dict(item,number=7), dict(item,number=9,pull_request={})])
    assert matches == [7]
    assert set(labels) == {"connection","safety-review","bug","needs-details"}
    assert classify(dict(item,title="[Device] GRBL"),[])[0] == ["device"]
    assert classify(dict(item,title="[Idea] PDF"),[])[0] == ["idea","files"]
