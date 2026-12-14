import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash,generateKeyPairSync,randomBytes,randomUUID,sign} from 'node:crypto';
import {once} from 'node:events';
import {makeReader,route} from '../claude-skills.mjs';

const {privateKey,publicKey}=generateKeyPairSync('ed25519');
const pub=publicKey.export({format:'der',type:'spki'}).subarray(-32).toString('base64');
const encoded=process.env.MSW_CLAUDE_PACK_B64;
const hash=x=>createHash('sha256').update(x).digest('hex');
process.env.PORT='0';
process.env.MSW_CLAUDE_PUBKEY=pub;
const {server}=await import('../server.mjs');
if(!server.listening)await once(server,'listening');
const base='http://127.0.0.1:'+server.address().port;
test.after(()=>server.close());
const request=(slug,offset=0,extra={})=>{
  const body=JSON.stringify({request_id:randomUUID(),slug,...extra});
  const ts=String(Math.floor(Date.now()/1000)+offset),nonce=randomBytes(16).toString('hex');
  const data=['msw-technical-core-360.v1','POST',route,ts,nonce,hash(body)].join('\n');
  const sig=sign(null,Buffer.from(data),privateKey).toString('base64');
  return {method:'POST',body,headers:{'Content-Type':'application/json','X-MSW-Time':ts,'X-MSW-Nonce':nonce,'X-MSW-Signature':sig}};
};
const send=req=>fetch(base+route,req);

test('fail closed on missing pack, wrong digest, and missing verification key',()=>{
  for(const input of [[undefined,pub],['e30=',pub],[encoded,undefined],[encoded,'bad']]){
    assert.deepEqual(makeReader(...input).status,{ready:false,count:0,passed:0,sha256:null});
  }
});
test('unauthorized reads, preflight and GET have no data or CORS',async()=>{
  for(const method of ['POST','OPTIONS','GET']){
    const res=await send({method});
    assert.ok([401,404,503].includes(res.status));
    assert.equal(res.headers.get('access-control-allow-origin'),null);
    assert.equal((await res.json()).error,'procedure_unavailable');
  }
});
test('signed retrieval matches every record, never changes the curriculum',{skip:!encoded},async()=>{
  const raw=Buffer.from(encoded,'base64'),rows=JSON.parse(raw).skills;
  assert.equal(rows.length,28);
  const health=await (await fetch(base+'/health')).json();
  assert.deepEqual(health.claude_skills,{ready:true,count:28,passed:28,sha256:hash(raw)});
  const listings=JSON.stringify([health,await (await fetch(base+'/api/curriculum')).json()]);
  for(const row of rows){
    const req=request(row.slug),res=await send(req);
    assert.equal(res.status,200);
    assert.equal(res.headers.get('access-control-allow-origin'),null);
    assert.match(res.headers.get('cache-control'),/no-store/);
    const payload=await res.json();
    assert.deepEqual(payload.skill,row);
    assert.equal(payload.request_sha256,hash(req.body));
    assert.equal(payload.request_id,JSON.parse(req.body).request_id);
    assert.equal(payload.pack_sha256,hash(raw));
    assert.equal(payload.actions_executed,false);
    assert.equal(payload.training_performed,false);
    assert.equal(listings.includes(row.procedure),false);
    assert.equal((await send(req)).status,409);
  }
});
test('expired, future, tampered and out-of-scope messages fail',{skip:!encoded},async()=>{
  const slug=JSON.parse(Buffer.from(encoded,'base64')).skills[0].slug;
  for (const req of [request(slug,-120),request(slug,150),{...request(slug),body:'{}'}]){
    assert.equal((await send(req)).status,401);
  }
  assert.equal((await send(request('unknown-fixture'))).status,404);
  assert.equal((await send(request('../file'))).status,400);
  assert.equal((await send(request(slug,0,{action:'run'}))).status,400);
});
