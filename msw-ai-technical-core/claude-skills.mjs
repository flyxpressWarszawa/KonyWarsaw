// Only the local data digest is public. Never pass the pack to a model or return it on a public route.
import {createHash,createPublicKey,verify} from 'node:crypto';

const SHA='c2c0feb99a38b87fbbc78d918f9ab0c6185608f93c7fbc22c87be9c00f191c43';
const hash=bytes=>createHash('sha256').update(bytes).digest('hex');
const validSlug=s=>typeof s==='string' && s.length<=64 && /^[a-z0-9]+(-[a-z0-9]+)*$/.test(s);
export const route='/api/internal/procedure';

export function makeReader(encoded, publicKey, now=()=>Math.floor(Date.now()/1000)) {
  const rows=new Map(), seen=new Map();
  let key=null,passed=0;
  function read(slug) {
    const skill=rows.get(slug);
    if(!skill)return null;
    return {skill:structuredClone(skill),pack_sha256:SHA,runtime:'local_retrieval',
      actions_executed:false,training_performed:false,inference_performed:false};
  }
  try {
    if(!encoded || encoded.length>65536)throw Error();
    const raw=Buffer.from(encoded,'base64');
    if(raw.toString('base64')!==encoded || hash(raw)!==SHA)throw Error();
    const {skills}=JSON.parse(raw.toString('utf8'));
    if(!Array.isArray(skills)||skills.length!==28)throw Error();
    for(const row of skills) {
      if(!validSlug(row.slug)||rows.has(row.slug)||!['title','procedure','check'].every(k=>typeof row[k]==='string'&&row[k].trim()))throw Error();
      rows.set(row.slug,row);
      const got=read(row.slug);
      if(JSON.stringify(got.skill)!==JSON.stringify(row)||got.actions_executed||got.training_performed)throw Error();
      passed++;
    }
    const bytes=Buffer.from(publicKey,'base64');
    if(bytes.length!==32||bytes.toString('base64')!==publicKey)throw Error();
    key=createPublicKey({format:'der',type:'spki',key:Buffer.concat([Buffer.from('302a300506032b6570032100','hex'),bytes])});
  } catch {
    rows.clear(); passed=0; key=null;
  }
  const status=Object.freeze({ready:!!key&&passed===28,count:rows.size,passed,sha256:key?SHA:null});
  async function handle(req,res) {
    const send=(code,obj)=>{
      res.writeHead(code,{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store, private',
        'X-Content-Type-Options':'nosniff','X-Robots-Tag':'noindex','Connection':'close'});
      res.end(JSON.stringify(obj));
    };
    const deny=(code=401)=>send(code,{error:'procedure_unavailable'});
    try {
      if(req.method!=='POST'||req.url!==route)return deny(404);
      if(!status.ready)return deny(503);
      const h=req.headers,ts=h['x-msw-time'],nonce=h['x-msw-nonce'],sig=h['x-msw-signature'];
      if(!/^\d{10}$/.test(ts||'')||Math.abs(now()-Number(ts))>90||!/^[0-9a-f]{32}$/.test(nonce||'')||
         !/^[A-Za-z0-9+/]{86}==$/.test(sig||''))return deny();
      if(h['transfer-encoding']||h['content-encoding']||!/^application\/json(?:;|$)/i.test(h['content-type']||''))return deny(415);
      const size=Number(h['content-length']);
      if(!Number.isInteger(size)||size<1||size>1024)return deny(413);
      req.setTimeout(5000,()=>req.destroy());
      let raw=Buffer.alloc(0);
      for await (const chunk of req) {
        if(raw.length+chunk.length>size)return deny(413);
        raw=Buffer.concat([raw,chunk]);
      }
      if(raw.length!==size)return deny(400);
      const digest=hash(raw),signed=['msw-technical-core-360.v1','POST',route,ts,nonce,digest].join('\n');
      if(Math.abs(now()-Number(ts))>90||!verify(null,Buffer.from(signed),key,Buffer.from(sig,'base64')))return deny();
      for(const [id,expiry] of seen)if(expiry<now())seen.delete(id);
      if(seen.has(nonce))return deny(409);
      if(seen.size>=512)return deny(429);
      seen.set(nonce,Number(ts)+90);
      const body=JSON.parse(raw.toString('utf8'));
      if(!body||Object.keys(body).length!==2||!validSlug(body.slug)||typeof body.request_id!=='string'||
         !/^[a-zA-Z0-9_-]{8,80}$/.test(body.request_id))return deny(400);
      const result=read(body.slug);
      if(!result)return deny(404);
      return send(200,{schema:'msw.technical-core.procedure.v1',request_id:body.request_id,request_sha256:digest,...result});
    } catch {
      if(!res.headersSent&&!res.destroyed)return deny(400);
    }
  }
  return {status,handle};
}
