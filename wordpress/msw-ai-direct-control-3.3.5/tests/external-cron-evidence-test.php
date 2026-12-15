<?php
function evidence($source,$previous,$now,$required,$max=2100){
    $last=null;$age=null;
    if($source==='cron'){$last=gmdate('c',$now);$age=0;}
    else{$previousSource=(string)($previous['source']??'');$candidate=(string)($previous['utc']??'');$ts=$candidate!==''?strtotime($candidate):false;
        if($previousSource==='cron' && is_int($ts) && $ts>0 && $ts<=($now+300)){$last=gmdate('c',$ts);$age=max(0,$now-$ts);}}
    $verified=$age!==null && $age<=$max;$status=$verified?'verified_recent':($age===null?'missing':'stale');if(!$required && !$verified)$status='not_required';
    return compact('verified','status','last','age');
}
function must($condition,$name){if(!$condition){fwrite(STDERR,"FAIL $name\n");exit(1);}}
$now=strtotime('2026-12-02T14:35:00Z');
$r=evidence('cron',[],$now,true);must($r['verified']&&$r['age']===0,'current cron');
$r=evidence('tool',['source'=>'cron','utc'=>'2026-12-02T14:20:00Z'],$now,true);must($r['verified']&&$r['age']===900,'recent prior cron');
$r=evidence('tool',['source'=>'cron','utc'=>'2026-12-02T13:35:00Z'],$now,true);must(!$r['verified']&&$r['status']==='stale','stale prior cron');
$r=evidence('tool',['source'=>'tool','utc'=>'2026-12-02T14:34:00Z'],$now,true);must(!$r['verified']&&$r['status']==='missing','wrong source');
$r=evidence('tool',['source'=>'cron','utc'=>'2026-12-02T16:00:00Z'],$now,true);must(!$r['verified']&&$r['status']==='missing','future clock fence');
$r=evidence('tool',[],$now,false);must(!$r['verified']&&$r['status']==='not_required','native cron mode');
echo "6 external cron evidence cases passed\n";
