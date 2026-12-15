// Local stdin/stdout adapter: no shell, network, logging or dispatch.
import {readFileSync,openSync,fstatSync,closeSync,constants} from 'node:fs';
import {createHash} from 'node:crypto';
import {routeSkill,adaptCatalogRecord} from './skill-match-pr63.mjs';
const PIN='080d1c857c8704de5605a014efd5c57a5401e16872e469fcdd1322716c4ca0e6';
const VERSION='36b03cf1fa0602d44519464ca7f32503f78edf0b6386195ccf2bab01dd4a0527';
const COUNT=746;
const no=status=>({status,matched:false,needsReview:true,domain:'other',industry:'unknown',intent:'unknown',matches:[],actionsExecuted:false,externalCalls:0,costUsd:0});
function loadCatalog(){
 const fd=openSync(new URL('./catalog.json',import.meta.url),constants.O_RDONLY|constants.O_NOFOLLOW);
 let raw;try{ const s=fstatSync(fd);if(!s.isFile()||s.size>500000||s.uid!==process.getuid()||s.nlink!==1||(s.mode&0o077)!==0)throw Error('catalog');raw=readFileSync(fd);}finally{closeSync(fd);}
 if(createHash('sha256').update(raw).digest('hex')!==PIN) throw Error('catalog');
 const rows=JSON.parse(raw.toString('utf8')), adapted=rows.map(adaptCatalogRecord);
 if(rows.length!==COUNT||adapted.some(r=>!r?.pinned)||new Set(adapted.map(r=>r.slug)).size!==COUNT||new Set(adapted.map(r=>r.identity)).size!==COUNT)throw Error('catalog');
 return rows;
}
function proof(catalog){
 const checks=[
 ['Skontroluj otrzymaną wycenę naprawy jacuzzi.', 'NO_MATCH', 'estimate-review','spa'],
 ['Zweryfikuj kosztorys wymiany zamka w drzwiach.', 'NO_MATCH', 'estimate-review','locksmith'],
 ['Napraw formularz ze zdjęciami i walidacją błędów.', 'CANDIDATES_ONLY', 'form-repair','unknown'],
 ['Wyślij SMS do klienta.', 'NO_MATCH', 'unsupported','unknown'],
 ['Zdiagnozuj awarię samochodu i jacuzzi.', 'NO_MATCH', 'ambiguous','automotive']
 ];
 for(const [q,status,intent,industry] of checks){ const r=routeSkill(q,catalog);if(r.status!==status||r.intent!==intent||r.industry!==industry||r.needsReview!==true||r.matches.some(m=>m.actionsExecuted!==false||m.reviewRequired!==true||m.pinned!==true))throw Error('selftest'); }
 for(const item of catalog){const r=routeSkill('skill: '+item.name,catalog,{limit:1});if(r.matches[0]?.id!==item.name||r.matches[0]?.pinned!==true||r.needsReview!==true)throw Error('selftest');}
 return {ok:true,version:VERSION,count:COUNT,explicitRoundTrips:COUNT,semanticPassed:checks.length,semanticTotal:checks.length,actionsExecuted:false,externalCalls:0,costUsd:0};
}
let output;
try {
 const args=process.argv.slice(2); const rows=loadCatalog();
 if(args.length===1&&args[0]==='--check') output=proof(rows);
 else if(args.length===0){
   let size=0;const chunks=[];for await(const chunk of process.stdin){size+=chunk.length;if(size>16000)throw Error('input');chunks.push(chunk);}
   const input=JSON.parse(Buffer.concat(chunks).toString('utf8'));
   if(!input||typeof input!=='object'||Array.isArray(input)||Object.keys(input).some(k=>!['query','limit'].includes(k)))throw Error('input');
   const r=routeSkill(input.query,rows,input.limit===undefined?{}:{limit:input.limit});
   output={...r,actionsExecuted:false,externalCalls:0,costUsd:0,catalogVersion:VERSION};
 }else throw Error('input');
}catch(e){output=no(e.message==='input'||e instanceof SyntaxError?'INVALID_INPUT':'HOLD');process.exitCode=2;}
console.log(JSON.stringify(output));
