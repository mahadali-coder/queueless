"""The example module's route sends no request text to OpenObserve (core/telemetry.py)."""

from telemetry_support import Rig

MARK = "zz-mark-hello-5d"


# spec: HELLO-5
def test_hello_name_never_exported(rig: Rig) -> None:
    answer = rig.client.get("/hello", params={"name": MARK}, headers={"User-Agent": MARK})
    assert MARK in answer.text  # the route really had the text
    rig.flush()
    assert rig.everything(), "nothing was sent: the test would prove nothing"
    assert MARK.encode() not in rig.everything()
    assert "GET /hello" in {s.name for s in rig.spans()}
