"""Direct Render form cannot acknowledge a lead before verified Baza storage."""
import hashlib
import json
import re
import shutil
import subprocess
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from msw_engine.lead_delivery import DeliveryUnavailable
from msw_engine.lead_form import (PrivacyDisclosureGate, PrivacyDisclosureVerifier,
                                  PublicLeadForm, TurnstileVerifier, _RETRY_SCRIPT)
from msw_engine.lead_intake import IntakeError
from msw_engine.lead_proxy import LeadProxy, create_server, load_privacy_disclosure


SOURCE = "mobilny-serwis-warszawa.pl"
SECRET = "local-source-secret-32-characters-minimum"
FORM_SECRET = "local-form-secret-32-characters-minimum"
NOW = 1796220000


def fields(page):
    def hidden(name):
        return re.search(r"name='" + name + r"' value='([^']+)'", page).group(1)
    return {"submission_id": hidden("submission_id"), "issued_at": hidden("issued_at"),
            "proof": hidden("proof"), "name": "Klient testowy", "email": "probe@example.invalid",
            "phone": "", "service": "Serwis bramy", "city": "Warszawa",
            "message": "Techniczny opis testowego zgłoszenia.", "consent": "yes",
            "website": "", "cf-turnstile-response": "challenge-token"}


class FormTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.tokens = []
        def send(raw):
            self.calls.append(raw)
            event = json.loads(raw)
            return {"schema": "msw.lead-delivery.v1", "stored": True, "readback_verified": True,
                    "source": event["source"], "external_id": event["external_id"],
                    "body_sha256": hashlib.sha256(raw).hexdigest(), "lead_id": "lead:" + "a" * 64}
        self.proxy = LeadProxy({SOURCE: SECRET}, send)
        self.form = PublicLeadForm(self.proxy, source=SOURCE, source_secret=SECRET,
                                   form_secret=FORM_SECRET, site_key="site-key",
                                   privacy_url="https://mobilny-serwis-warszawa.pl/prywatnosc/",
                                   verify_human=lambda token, ident: self.tokens.append((token, ident)) or True)
        self.values = fields(self.form.page(now=NOW))

    def raw(self, values=None):
        return urlencode(values or self.values).encode()

    def enable_live(self):
        gate = PrivacyDisclosureGate(lambda: True)
        self.assertTrue(gate(force=True))
        self.form = PublicLeadForm(self.proxy, source=SOURCE, source_secret=SECRET,
                                   form_secret=FORM_SECRET, site_key="site-key",
                                   privacy_url="https://mobilny-serwis-warszawa.pl/prywatnosc/",
                                   verify_human=lambda token, ident:
                                       self.tokens.append((token, ident)) or True,
                                   test_only=False, privacy_disclosure_verified=True,
                                   privacy_gate=gate)
        self.values = fields(self.form.page(now=NOW))

    def test_live_form_requires_verified_external_disclosure(self):
        with self.assertRaisesRegex(ValueError, "privacy_disclosure_unverified"):
            PublicLeadForm(self.proxy, source=SOURCE, source_secret=SECRET,
                           form_secret=FORM_SECRET, site_key="site-key",
                           privacy_url="https://mobilny-serwis-warszawa.pl/polityka/",
                           verify_human=lambda *_: True, test_only=False)
        gate = PrivacyDisclosureGate(lambda: True)
        self.assertTrue(gate(force=True))
        live = PublicLeadForm(self.proxy, source=SOURCE, source_secret=SECRET,
                              form_secret=FORM_SECRET, site_key="site-key",
                              privacy_url="https://mobilny-serwis-warszawa.pl/polityka/",
                              verify_human=lambda *_: True, test_only=False,
                              privacy_disclosure_verified=True, privacy_gate=gate)
        self.assertFalse(live.test_only)

    def test_privacy_document_requires_marker_and_both_processors(self):
        valid = b"<html>MSW-LEAD-PRIVACY-V1 Render Cloudflare Turnstile</html>"
        self.assertTrue(PrivacyDisclosureVerifier.document_is_valid(valid))
        self.assertTrue(PrivacyDisclosureVerifier.document_is_valid(
            b"x" * 70000 + valid))
        self.assertFalse(PrivacyDisclosureVerifier.document_is_valid(
            b"x" * (PrivacyDisclosureVerifier.MAX_DOCUMENT_BYTES + 1)))
        self.assertFalse(PrivacyDisclosureVerifier.document_is_valid(
            b"<html>Render Cloudflare Turnstile</html>"))
        self.assertFalse(PrivacyDisclosureVerifier.document_is_valid(
            b"<html>MSW-LEAD-PRIVACY-V1 Render</html>"))
        with self.assertRaisesRegex(ValueError, "privacy_url_invalid"):
            PrivacyDisclosureVerifier("http://mobilny-serwis-warszawa.pl/polityka/")
        with self.assertRaisesRegex(ValueError, "privacy_url_invalid"):
            PrivacyDisclosureVerifier("https://foreign.example/polityka/")

    def test_privacy_gate_expires_and_fails_closed(self):
        now = [100.0]
        results = [True, False]
        gate = PrivacyDisclosureGate(lambda: results.pop(0), ttl_seconds=60,
                                     clock=lambda: now[0])
        self.assertTrue(gate(force=True))
        self.assertTrue(gate())
        self.assertTrue(gate.cached())
        now[0] += 60
        self.assertFalse(gate.cached())
        self.assertFalse(gate())
        self.assertFalse(gate.cached())

    def test_disabled_form_reports_boot_verified_disclosure_without_opening_routes(self):
        seen = []
        privacy_url = "https://mobilny-serwis-warszawa.pl/polityka-prywatnosci-msw/"
        gate, verified = load_privacy_disclosure(
            {"MSW_PRIVACY_URL": privacy_url},
            verifier_factory=lambda url: seen.append(url) or (lambda: True))
        self.assertEqual(seen, [privacy_url])
        self.assertTrue(verified)
        self.assertTrue(gate.cached())
        server = create_server(self.proxy, 0, host="127.0.0.1",
                               privacy_disclosure_verified=verified)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        with urlopen(url + "/health", timeout=3) as response:
            health = json.load(response)
        self.assertTrue(health["privacy_disclosure_verified"])
        self.assertFalse(health["public_form_enabled"])
        self.assertFalse(health["customer_traffic_enabled"])
        with self.assertRaises(HTTPError) as error:
            urlopen(url + "/zgloszenie", timeout=3)
        self.assertEqual(error.exception.code, 404)

    def test_absent_privacy_url_stays_unverified_without_a_probe(self):
        gate, verified = load_privacy_disclosure(
            {}, verifier_factory=lambda _: self.fail("unexpected privacy probe"))
        self.assertIsNone(gate)
        self.assertFalse(verified)

    def test_live_route_closes_when_disclosure_becomes_invalid(self):
        now = [100.0]
        results = [True, False]
        gate = PrivacyDisclosureGate(lambda: results.pop(0), ttl_seconds=60,
                                     clock=lambda: now[0])
        self.assertTrue(gate(force=True))
        live = PublicLeadForm(self.proxy, source=SOURCE, source_secret=SECRET,
                              form_secret=FORM_SECRET, site_key="site-key",
                              privacy_url="https://mobilny-serwis-warszawa.pl/polityka/",
                              verify_human=lambda *_: True, test_only=False,
                              privacy_disclosure_verified=True, privacy_gate=gate)
        server = create_server(self.proxy, 0, host="127.0.0.1", public_form=live)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        with urlopen(url + "/zgloszenie", timeout=3) as response:
            self.assertEqual(response.status, 200)
        now[0] += 60
        with self.assertRaises(HTTPError) as error:
            urlopen(url + "/zgloszenie", timeout=3)
        self.assertEqual(error.exception.code, 503)
        self.assertEqual(json.load(error.exception)["error"], "privacy_disclosure_unverified")
        with urlopen(url + "/health", timeout=3) as response:
            health = json.load(response)
        self.assertFalse(health["privacy_disclosure_verified"])

    def test_processor_disclosure_precedes_consent(self):
        page = self.form.page(now=NOW)
        disclosure = page.index("Formularz jest obsługiwany technicznie przez Render")
        consent = page.index("name='consent'")
        self.assertLess(disclosure, consent)
        self.assertIn("Cloudflare Turnstile (ochrona przed spamem)", page)
        self.assertIn("prywatnej Bazy MSW", page)
        self.assertIn("rel='noopener noreferrer'", page)
        self.assertIn("maksymalnie przez 2 godziny", page)
        self.assertIn("wyłącznie w tej przeglądarce", page)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for browser retry simulation")
    def test_browser_close_restores_exact_pending_form_and_clears_after_readback(self):
        harness = r"""
const vm=require('node:vm'),assert=require('node:assert/strict');
const {webcrypto}=require('node:crypto'),script=require('node:fs').readFileSync(0,'utf8');
const saved=new Map(),initial=1796220000;
const base={name:'Klient testowy',email:'probe@example.invalid',phone:'',
  service:'Serwis bramy',city:'Warszawa',message:'Techniczny opis testowego zgłoszenia.',
  consent:'yes',website:'','cf-turnstile-response':'challenge-token-1'};
function page(id,answer,now=initial+1,seed=base){
  const values={...seed,submission_id:id,issued_at:String(initial),proof:'a'.repeat(64)};
  const elements=Object.fromEntries(Object.entries(values).map(([k,v])=>[k,{value:v}]));
  elements.consent.checked=values.consent==='yes';
  const button={disabled:false},result={textContent:''},handlers={};
  const form={elements,action:'/v1/public-leads',querySelector:()=>button,
    addEventListener:(event,handler)=>handlers[event]=handler};
  const storage={getItem:k=>saved.get(k)||null,setItem:(k,v)=>saved.set(k,v),
    removeItem:k=>saved.delete(k)};
  let calls=0;
  const context={document:{getElementById:id=>id==='lead'?form:result},
    localStorage:storage,crypto:webcrypto,TextEncoder,URLSearchParams,
    FormData:class{*[Symbol.iterator](){for(const [k,v] of Object.entries(elements)){
      if(k!=='consent'||v.checked)yield [k,v.value];
    }}},
    fetch:async(_url,options)=>{calls++;return answer(options)},
    Date:class extends Date{static now(){return now*1000}},window:{turnstile:{reset(){}}}};
  vm.runInNewContext(script,context);
  return {form,button,result,submit:()=>handlers.submit({preventDefault(){}}),calls:()=>calls};
}
(async()=>{
  let firstBody='';
  const one=page('1'.repeat(32),async options=>{
    firstBody=String(options.body);
    return {ok:false,status:503,json:async()=>({error:'delivery_unavailable'})};
  });
  await one.submit();
  assert.equal(one.calls(),1);
  const pending=saved.get('msw.lead.pending.v2');
  assert.ok(pending);
  const record=JSON.parse(pending);
  assert.equal(record.id,'1'.repeat(32));
  assert.equal(record.fields.email,'probe@example.invalid');
  assert.equal(record.fields.message,'Techniczny opis testowego zgłoszenia.');
  assert.equal(record.fields.consent,true);
  assert.equal(Object.hasOwn(record.fields,'website'),false);
  assert.equal(Object.hasOwn(record.fields,'cf-turnstile-response'),false);

  const blank={name:'',email:'',phone:'',service:'',city:'',message:'',
    consent:'yes',website:'','cf-turnstile-response':'challenge-token-2'};
  const two=page('2'.repeat(32),async options=>{
    const secondBody=String(options.body);
    const first=new URLSearchParams(firstBody),second=new URLSearchParams(secondBody);
    first.delete('cf-turnstile-response');second.delete('cf-turnstile-response');
    assert.equal(String(second),String(first));
    assert.equal(new URLSearchParams(secondBody).get('cf-turnstile-response'),'challenge-token-2');
    return {ok:true,status:200,json:async()=>({stored:true,baza_readback_verified:true,
      external_id:'render-'+('1'.repeat(32))})};
  },initial+2,blank);
  assert.equal(two.form.elements.submission_id.value,'1'.repeat(32));
  assert.equal(two.form.elements.email.value,'probe@example.invalid');
  assert.equal(two.form.elements.message.value,'Techniczny opis testowego zgłoszenia.');
  assert.equal(two.form.elements.consent.checked,true);
  await two.submit();
  assert.equal(two.calls(),1);
  assert.equal(saved.size,0);
  assert.equal(two.button.disabled,true);

  const expired=JSON.stringify({id:'3'.repeat(32),issued:String(initial-7201),
    proof:'a'.repeat(64),digest:'b'.repeat(64),fields:{...base,consent:true}});
  saved.set('msw.lead.pending.v2',expired);
  const three=page('4'.repeat(32),async()=>{throw Error('must not fetch')});
  await three.submit();
  assert.equal(three.calls(),0);
  assert.equal(three.button.disabled,true);
  const tombstone=saved.get('msw.lead.pending.v2');
  assert.ok(tombstone);
  assert.equal(tombstone.includes('probe@example.invalid'),false);
  assert.equal(JSON.parse(tombstone).blocked,true);
})().catch(err=>{console.error(err);process.exitCode=1});
"""
        result = subprocess.run(["node", "-e", harness], input=_RETRY_SCRIPT,
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_receipt_only_after_matching_readback_and_exact_retry(self):
        self.enable_live()
        first = self.form.accept(self.raw(), now=NOW + 1)
        second = self.form.accept(self.raw(), now=NOW + 2)
        self.assertEqual(first, second)
        self.assertTrue(first["baza_readback_verified"])
        self.assertEqual(self.calls, [self.calls[0], self.calls[0]])
        self.assertNotIn("probe@example.invalid", json.dumps(first))
        changed = dict(self.values, message="Inny techniczny opis zgłoszenia testowego.")
        self.assertNotEqual(hashlib.sha256(self.raw(changed)).hexdigest(), hashlib.sha256(self.raw()).hexdigest())

    def test_synthetic_contact_uses_cleanup_scoped_identity(self):
        values = dict(self.values, name="Próba techniczna")
        receipt = self.form.accept(self.raw(values), now=NOW + 1)
        self.assertTrue(receipt["external_id"].startswith("probe-"))
        self.assertEqual(json.loads(self.calls[0])["contact"]["email"], "probe@example.invalid")

    def test_test_only_mode_rejects_customer_details_before_delivery(self):
        with self.assertRaises(IntakeError) as error:
            self.form.accept(self.raw(), now=NOW + 1)
        self.assertEqual(error.exception.status, 403)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.tokens, [])

    def test_invalid_proof_honeypot_and_missing_consent_never_send(self):
        for values in [dict(self.values, proof="0" * 64),
                       dict(self.values, website="filled"), dict(self.values, consent="no")]:
            with self.assertRaises(IntakeError) as error:
                self.form.accept(self.raw(values), now=NOW + 1)
            self.assertEqual(error.exception.status, 422)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.tokens, [])

    def test_failed_human_verification_and_baza_timeout_never_ack(self):
        self.enable_live()
        self.form.verify_human = lambda *_: False
        with self.assertRaises(IntakeError) as error:
            self.form.accept(self.raw(), now=NOW + 1)
        self.assertEqual(error.exception.status, 403)
        self.assertEqual(self.calls, [])
        self.form.verify_human = lambda *_: True
        self.proxy.send = lambda _: (_ for _ in ()).throw(DeliveryUnavailable("unknown"))
        with self.assertRaises(IntakeError) as error:
            self.form.accept(self.raw(), now=NOW + 1)
        self.assertEqual(error.exception.status, 503)

    def test_http_route_is_off_by_default(self):
        server = create_server(self.proxy, 0, host="127.0.0.1")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/zgloszenie"
        with urlopen(url.replace("/zgloszenie", "/health"), timeout=3) as response:
            health = json.load(response)
        self.assertEqual(health["public_form_enabled"], False)
        self.assertEqual(health["public_form_live"], False)
        self.assertEqual(health["public_intake_ready"], False)
        self.assertEqual(health["customer_traffic_enabled"], False)
        self.assertEqual(health["combo_intake_ready"], False)
        self.assertIsInstance(health["cold_start_window"], bool)
        with self.assertRaises(HTTPError) as error:
            urlopen(url, timeout=3)
        self.assertEqual(error.exception.code, 404)

    def test_health_distinguishes_combo_overlay_from_public_form(self):
        server = create_server(self.proxy, 0, host="127.0.0.1",
                               combo_secret_overlay_configured=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/health"
        with urlopen(url, timeout=3) as response:
            health = json.load(response)
        self.assertFalse(health["customer_traffic_enabled"])
        self.assertTrue(health["combo_secret_overlay_configured"])
        self.assertFalse(health["combo_sender_confirmed"])
        self.assertFalse(health["combo_cron_confirmed"])
        self.assertFalse(health["combo_intake_ready"])
        self.assertFalse(health["public_intake_ready"])

    def test_combo_static_flags_do_not_replace_fresh_cron_proof(self):
        server = create_server(self.proxy, 0, host="127.0.0.1",
                               combo_secret_overlay_configured=True,
                               combo_sender_confirmed=True,
                               combo_cron_confirmed=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/health"
        with urlopen(url, timeout=3) as response:
            health = json.load(response)
        self.assertTrue(health["combo_secret_overlay_configured"])
        self.assertTrue(health["combo_sender_configured"])
        self.assertFalse(health["combo_sender_fresh"])
        self.assertFalse(health["combo_sender_confirmed"])
        self.assertTrue(health["combo_cron_configured"])
        self.assertFalse(health["combo_cron_fresh"])
        self.assertFalse(health["combo_cron_confirmed"])
        self.assertEqual(health["combo_blockers"], [
            "sender_preflight_missing_or_stale", "heartbeat_missing_or_stale",
            "privacy_disclosure_unverified"])
        self.assertFalse(health["privacy_disclosure_verified"])
        self.assertFalse(health["combo_intake_ready"])
        self.assertFalse(health["customer_traffic_enabled"])

    def test_http_route_when_enabled_returns_verified_receipt(self):
        self.enable_live()
        server = create_server(self.proxy, 0, host="127.0.0.1", public_form=self.form)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        with urlopen(url + "/health", timeout=3) as response:
            health = json.load(response)
        self.assertEqual(health["public_form_enabled"], True)
        self.assertEqual(health["public_form_live"], True)
        self.assertEqual(health["public_intake_ready"], True)
        self.assertEqual(health["customer_traffic_enabled"], True)
        with urlopen(url + "/zgloszenie", timeout=3) as response:
            page = response.read().decode()
        values = fields(page)
        request = Request(url + "/v1/public-leads", data=self.raw(values),
                          headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
        with urlopen(request, timeout=3) as response:
            result = json.load(response)
        self.assertEqual(result["stored"], True)
        self.assertEqual(result["baza_readback_verified"], True)

    def test_http_baza_outage_returns_503_then_same_form_receives_receipt(self):
        self.enable_live()
        saved_send = self.proxy.send
        attempts = []
        def uncertain_then_store(raw):
            attempts.append(raw)
            if len(attempts) == 1:
                raise DeliveryUnavailable("baza_timeout")
            return saved_send(raw)
        self.proxy.send = uncertain_then_store
        server = create_server(self.proxy, 0, host="127.0.0.1", public_form=self.form)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        with urlopen(url + "/zgloszenie", timeout=3) as response:
            values = fields(response.read().decode())
        request = Request(url + "/v1/public-leads", data=self.raw(values),
                          headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
        with self.assertRaises(HTTPError) as error:
            urlopen(request, timeout=3)
        self.assertEqual(error.exception.code, 503)
        self.assertFalse(json.load(error.exception).get("stored", False))
        with urlopen(request, timeout=3) as response:
            receipt = json.load(response)
        self.assertTrue(receipt["baza_readback_verified"])
        self.assertEqual(attempts, [attempts[0], attempts[0]])
        self.assertEqual(len(self.calls), 1)

    def test_turnstile_requires_matching_hostname_and_action(self):
        class FakeResponse:
            def __init__(self, value):
                self.value = value
            def __enter__(self):
                return self
            def __exit__(self, *_):
                return False
            def read(self, _):
                return json.dumps(self.value).encode()
        class FakeOpener:
            def __init__(self, value):
                self.value = value
            def open(self, request, timeout):
                self.assert_request(request, timeout)
                return FakeResponse(self.value)
            def assert_request(self, request, timeout):
                self.test_case.assertEqual(request.full_url, "https://challenges.cloudflare.com/turnstile/v0/siteverify")
                self.test_case.assertEqual(timeout, 8)
        verifier = TurnstileVerifier("local-turnstile-secret-32-characters", "msw-lead-ingress-pilot.onrender.com")
        for value, expected in [
            ({"success": True, "hostname": "msw-lead-ingress-pilot.onrender.com", "action": "msw_lead"}, True),
            ({"success": True, "hostname": "foreign.example", "action": "msw_lead"}, False),
            ({"success": True, "hostname": "msw-lead-ingress-pilot.onrender.com", "action": "other"}, False),
            ({"success": False, "hostname": "msw-lead-ingress-pilot.onrender.com", "action": "msw_lead"}, False),
        ]:
            fake = FakeOpener(value)
            fake.test_case = self
            with patch("msw_engine.lead_form.build_opener", return_value=fake):
                self.assertEqual(verifier("challenge-token", self.values["submission_id"]), expected)


if __name__ == "__main__":
    unittest.main()


