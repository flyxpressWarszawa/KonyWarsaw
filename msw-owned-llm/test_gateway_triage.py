"""Offline regression using the actual gateway AST. No network, secrets or real clients."""
import ast, copy, hashlib, io, json, threading, time, unittest
from pathlib import Path
from collections import deque
from email.message import Message
import leadtriage

SOURCE=Path(__file__).with_name("gateway.py")
class Fault(Exception):
    def __init__(self,code,status=400):self.code,self.status=code,status

def select_method(class_name,method_name,namespace):
    tree=ast.parse(SOURCE.read_text(encoding="utf-8"))
    cls=next(x for x in tree.body if isinstance(x,ast.ClassDef) and x.name==class_name)
    fn=next(x for x in cls.body if isinstance(x,ast.FunctionDef) and x.name==method_name)
    testcls=ast.ClassDef(name="SelectedClass",bases=[],keywords=[],body=[copy.deepcopy(fn)],decorator_list=[])
    mod=ast.fix_missing_locations(ast.Module(body=[testcls],type_ignores=[]))
    exec(compile(mod,str(SOURCE),"exec"),namespace)
    return namespace["SelectedClass"]

class Proc:
    def poll(self):return None

class TestGatewayTriage(unittest.TestCase):
    def make_runtime(self,category):
        cls=select_method("ModelRuntime","triage",{"Fault":Fault,"leadtriage":leadtriage,"time":time,"json":json})
        obj=cls()
        obj.ready=True; obj.proc=Proc(); obj.calls=deque(); obj.lock=threading.Lock()
        def backend(path,payload):
            if path=="/tokenize":return {"tokens":[1,2,3]}
            if path=="/completion":return {"content":json.dumps({"category":category}),"tokens_predicted":8}
            raise AssertionError(path)
        obj.backend=backend
        return obj
    def prompt(self):return leadtriage.PREFIX+json.dumps({"description":"Pod zlewem kapie woda z syfonu."},ensure_ascii=False)

    def test_correct_label_stays_unverified(self):
        r=self.make_runtime("plumbing").triage(self.prompt())
        self.assertEqual(r["category"],"plumbing")
        self.assertFalse(r["classification_verified"])
        self.assertFalse(r["actions_executed"])

    def test_wrong_category_requires_review(self):
        outcome=self.make_runtime("welding").triage(self.prompt())
        self.assertEqual(outcome["category"],"plumbing")
        self.assertEqual(outcome["classification_source"],"msw_rules_after_model_disagreement")
        self.assertTrue(outcome["model_invoked"])
        self.assertTrue(outcome["review_required"])
        self.assertFalse(outcome["classification_verified"])
        self.assertFalse(outcome["actions_executed"])

    def test_shared_rate_limit(self):
        rt=self.make_runtime("plumbing")
        for _ in range(4):self.assertEqual(rt.triage(self.prompt())["category"],"plumbing")
        with self.assertRaises(Fault) as ctx:rt.triage(self.prompt())
        self.assertEqual((ctx.exception.code,ctx.exception.status),("rate_limit",429))

    def test_signed_handler_uses_constrained_runtime(self):
        class Runner:
            called=False
            def triage(self,prompt):
                self.called=True
                return {"text":'{"category":"plumbing"}',"category":"plumbing","classification_verified":False,"actions_executed":False}
            def generate(self,prompt):raise AssertionError("general generation forbidden for triage")
        class Auth:
            def authorize(self,*args):pass
        runner=Runner()
        namespace={"Fault":Fault,"RUNTIME":runner,"SITE_AUTH":Auth(),"AUTH":None,
                   "LIMIT":8192,"parse_lead_request":lambda raw:json.loads(raw),
                   "parse_request":None,"parse_hf_request":None,"json":json,"leadtriage":leadtriage,
                   "sha":lambda raw:hashlib.sha256(raw).hexdigest()}
        Handler=select_method("Handler","do_POST",namespace)
        h=Handler()
        payload=json.dumps({"request_id":"synthetic-001","description":"Pod zlewem kapie woda z syfonu."},ensure_ascii=False).encode()
        h.path="/v1/lead-triage"; h.rfile=io.BytesIO(payload)
        h.headers=Message();h.headers["Content-Type"]="application/json";h.headers["Content-Length"]=str(len(payload))
        replies=[];h.reply=lambda code,body:replies.append((code,body))
        h.do_POST()
        self.assertEqual(replies[0][0],200,replies)
        self.assertTrue(runner.called)
        self.assertEqual(replies[0][1]["category"],"plumbing")
        self.assertFalse(replies[0][1]["wordPress_result_saved"])

if __name__=="__main__":unittest.main()
