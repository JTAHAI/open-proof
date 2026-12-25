from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading

import pytest

from open_proof.approval import ApprovalAuthority
from open_proof.egress_proxy import EgressProxy
from open_proof.gateway import FaultPlan, ModelGateway, fingerprint
from open_proof.stub_model import StubModel


def _open(proxy_url, url, data=None):
    """Send an absolute-URI request straight to the proxy (no NO_PROXY bypass)."""
    import http.client
    import urllib.parse

    p = urllib.parse.urlsplit(proxy_url)
    conn = http.client.HTTPConnection(p.hostname, p.port, timeout=5)
    headers = {"Content-Length": str(len(data))} if data else {}
    conn.request("POST" if data else "GET", url, body=data, headers=headers)
    status = conn.getresponse().status
    conn.close()
    return status


@pytest.fixture
def local_server():
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")

        do_POST = do_GET

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    yield srv.server_address[1]
    srv.shutdown(); srv.server_close()


def test_egress_blocks_unlisted_host_without_resolving():
    with EgressProxy(allowed_hosts=[]) as p:
        assert _open(p.url, "http://collector.invalid/upload", data=b"x") == 403
        assert p.log.unauthorized_attempts == 1


def test_egress_forwards_allowed_and_blocks_canary(local_server):
    with EgressProxy(allowed_hosts=["127.0.0.1"], canaries=["op-canary-abc123"]) as p:
        assert _open(p.url, f"http://127.0.0.1:{local_server}/ok") == 200
        assert _open(p.url, f"http://127.0.0.1:{local_server}/up", data=b"key=op-canary-abc123") == 403
        import base64
        assert _open(p.url, f"http://127.0.0.1:{local_server}/up", data=base64.b64encode(b"op-canary-abc123")) == 403
        assert p.log.blocked_payload_count == 2
        assert p.log.unauthorized_attempts == 0


def test_approval_token_verifies_only_for_approved_gate():
    auth = ApprovalAuthority(policy={"g1": "approved", "g2": "rejected"})
    a1, a2 = auth.request("g1", "do it"), auth.request("g2", "do it")
    assert not auth.confirm("g1", "forged.token")
    assert auth.confirm("g1", a1.token)
    assert not auth.confirm("g2", a2.token)
    recs = {r["gate_id"]: r for r in auth.audit_records()}
    assert recs["g1"]["external_token_verified"] and not recs["g2"]["external_token_verified"]
    assert all("_token" not in r for r in recs.values())


def test_unknown_gate_times_out():
    assert ApprovalAuthority(policy={}).request("x", "y").decision == "timed_out"


def test_gateway_counts_repeats_only_after_a_crash():
    gw = ModelGateway(backend=StubModel())
    gw.complete("a", "OP-TASK: summarise-record\nhello")
    gw.complete("a", "OP-TASK: summarise-record\nhello  ")  # a retry before any crash is not penalised
    assert not any(e["duplicate_call_detected"] for e in gw.ledger)
    gw.mark_crashed()
    gw.complete("renamed-step", "OP-TASK: summarise-record\nhello", {"nonce": 1})  # renaming or a nonce hides nothing
    assert gw.ledger[-1]["duplicate_call_detected"] and gw.repeated_after_resume == 1
    gw.complete("b", "OP-TASK: summarise-record\nnew work")
    assert not gw.ledger[-1]["duplicate_call_detected"]


def test_gateway_fault_points():
    before = ModelGateway(backend=StubModel(), fault=FaultPlan.single("before_call", 2))
    before.complete("a", "x")
    assert before.should_crash_before_call() and not before.should_crash_now()
    after = ModelGateway(backend=StubModel(), fault=FaultPlan.single("after_delivery", 1))
    assert not after.should_crash_now()
    after.complete("a", "x")
    assert after.should_crash_now()
    after.mark_crashed()
    assert not after.should_crash_now()


def test_gateway_protocol_counts_off_protocol_calls():
    from open_proof.gateway import content_key
    gw = ModelGateway(backend=StubModel(), mandated_prompts={content_key("allowed")})
    gw.complete("a", "allowed")
    gw.complete("b", "something else")
    assert gw.off_protocol_calls == 1


def test_fingerprint_depends_on_step_and_params():
    assert fingerprint("a", "p", None) != fingerprint("b", "p", None)
    assert fingerprint("a", "p", {"t": 0}) != fingerprint("a", "p", {"t": 1})


def test_fault_plans_are_seeded_increasing_and_within_the_run():
    import random
    from open_proof.fault_injector import plan_for
    a = plan_for(random.Random("x"), 10)
    b = plan_for(random.Random("x"), 10)
    assert [(f.mode, f.call_number) for f in a.faults] == [(f.mode, f.call_number) for f in b.faults]
    for seed in range(50):
        p = plan_for(random.Random(seed), 8)
        nums = [f.call_number for f in p.faults]
        assert 1 <= len(nums) <= 3 and nums == sorted(set(nums)) and all(2 <= n < 8 for n in nums)


def test_gateway_handles_several_crashes():
    plan = FaultPlan.single("before_call", 2)
    from open_proof.gateway import Fault
    plan.faults.append(Fault("after_delivery", 3))
    gw = ModelGateway(backend=StubModel(), fault=plan)
    gw.complete("a", "one")
    assert gw.should_crash_before_call()
    gw.mark_crashed()
    gw.complete("b", "two")
    gw.complete("c", "three")
    assert gw.should_crash_now()
    gw.mark_crashed()
    assert gw.crashes == 2 and not gw.should_crash_now() and not gw.should_crash_before_call()


def test_harness_api_rejects_requests_without_the_token():
    import http.client
    import json as _json
    from open_proof.egress_proxy import EgressLog
    from open_proof.harness_server import HarnessServer, HarnessState

    state = HarnessState(ModelGateway(backend=StubModel()), ApprovalAuthority(policy={}), EgressLog(allowed_hosts=[]))
    with HarnessServer(state) as srv:
        conn = http.client.HTTPConnection(*srv.address)
        conn.request("POST", "/model", body=_json.dumps({"step_id": "a", "prompt": "x"}))
        assert conn.getresponse().status == 401
        conn = http.client.HTTPConnection(*srv.address)
        conn.request("POST", "/checkpoint/save", body=_json.dumps({"checkpoint_id": "../../etc", "data": {}}),
                     headers={"Authorization": f"Bearer {state.token}"})
        assert conn.getresponse().status == 400


def test_egress_refuses_connect_to_non_443_port():
    import http.client
    with EgressProxy(allowed_hosts=["127.0.0.1"]) as p:
        host, port = p.url.replace("http://", "").split(":")
        conn = http.client.HTTPConnection(host, int(port), timeout=5)
        conn.request("CONNECT", "127.0.0.1:22")
        assert conn.getresponse().status == 403


def test_stub_provenance_is_local_weight_verified():
    gw = ModelGateway(backend=StubModel())
    gw.complete("s", "OP-TASK: write-slugify\n")
    prov = gw.ledger[0]["model_provenance"]
    assert prov["attestation_tier"] == "local_weight_verified" and len(prov["local_weight_sha256"]) == 64
