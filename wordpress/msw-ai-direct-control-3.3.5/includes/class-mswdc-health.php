<?php
if (!defined('ABSPATH')) { exit; }
/** Limited, auditable automatic repairs. No arbitrary plugin code execution. */
final class MSWDC_Health {
    const REPORT = 'mswdc_report';
    const EVENTS = 'mswdc_events';
    const BASELINE = 'mswdc_active_baseline';
    const LOCK = 'mswdc_health_lock';
    const RUN = 'mswdc_health_tick';
    const FREQ = 'mswdc_every_15_minutes';
    const EXTERNAL_CRON_MAX_AGE = 2100;

    public static function schedules($arr) {
        $arr[self::FREQ] = ['interval'=>900, 'display'=>'MSW Direct - 15 minutes'];
        return $arr;
    }
    public static function ensure_own_cron() {
        if (is_multisite()) { return; }
        if (!wp_next_scheduled(self::RUN) && isset(wp_get_schedules()[self::FREQ])) {
            wp_schedule_event(time()+180,self::FREQ,self::RUN);
        }
    }
    public static function capture_baseline() {
        // Record once: later intentional deactivations are not undone.
        if (get_option(self::BASELINE, false)!==false) { return; }
        add_option(self::BASELINE, [
            'at'=>gmdate('c'),
            'active_plugins'=>array_values(array_filter((array)get_option('active_plugins',[]),'is_string')),
            'neural_cron'=>array_fill_keys(['mswn_learning_tick','mswn_training_tick','mswn_business_daily'],false),
        ], '', false);
        $old = get_option(self::BASELINE, []);
        foreach ($old['neural_cron'] as $key=>$value) { $old['neural_cron'][$key]=(bool)wp_next_scheduled($key); }
        update_option(self::BASELINE,$old,false);
    }
    private static function append_event($code,$subject,$state) {
        $ev = ['utc'=>gmdate('c'),'code'=>sanitize_key($code),
            'subject'=>substr(preg_replace('/[^a-zA-Z0-9_\-\.\/]/','',(string)$subject),0,120),
            'state'=>sanitize_key($state)];
        $old = (array)get_option(self::EVENTS,[]);
        $old[]=$ev;
        update_option(self::EVENTS,array_slice($old,-120),false);
        do_action('msw_ai_selfheal_event',$ev);
        do_action('mswn_maintenance_signal',$ev);
    }
    private static function neural_settings() {
        if (!class_exists('MSWNeural\\Engine')) { return []; }
        try { return (array) \MSWNeural\Engine::get('settings',[]); }
        catch (Throwable $e) { return []; }
    }
    private static function known_hooks() {
        return ['mswn_learning_tick'=>'mswn_ten_minutes',
            'mswn_training_tick'=>'mswn_ten_minutes',
            'mswn_business_daily'=>'daily'];
    }
    private static function external_cron_evidence($source,$previous_report,$now,$required) {
        $source=sanitize_key((string)$source);
        $last_utc='';
        $age=null;
        if ($source==='cron') {
            $last_utc=gmdate('c',$now);
            $age=0;
        } else {
            $previous_source=sanitize_key((string)($previous_report['source']??''));
            $candidate=(string)($previous_report['utc']??'');
            $ts=$candidate!==''?strtotime($candidate):false;
            if ($previous_source==='cron' && is_int($ts) && $ts>0 && $ts<=($now+300)) {
                $last_utc=gmdate('c',$ts);
                $age=max(0,$now-$ts);
            }
        }
        $verified=$age!==null && $age<=self::EXTERNAL_CRON_MAX_AGE;
        $status=$verified?'verified_recent':($age===null?'missing':'stale');
        if (!$required && !$verified) $status='not_required';
        return [
            'required'=>(bool)$required,
            'verified'=>$verified,
            'status'=>$status,
            'last_success_utc'=>$last_utc?:null,
            'age_seconds'=>$age,
            'max_age_seconds'=>self::EXTERNAL_CRON_MAX_AGE,
        ];
    }
    private static function intended($hook,$s) {
        if (empty($s['auto_train'])) { return false; }
        if ($hook==='mswn_learning_tick') { return !empty($s['learning_enabled']); }
        if ($hook==='mswn_business_daily') { return !empty($s['business_enabled']); }
        return $hook==='mswn_training_tick';
    }
    public static function run($repair=false,$source='tool') {
        if (is_multisite()) { return new WP_Error('mswdc_multisite','Na multisite wymagany jest osobny plan.', ['status'=>409]); }
        if (get_transient(self::LOCK)) { return ['state'=>'busy','source'=>$source]; }
        set_transient(self::LOCK,1,180);
        try { return self::scan($repair,$source); }
        finally { delete_transient(self::LOCK); }
    }
    private static function scan($repair,$source) {
        global $wpdb;
        $report = ['version'=>MSWDC_VERSION,'utc'=>gmdate('c'),'source'=>$source,
            'mode'=>$repair?'safe_repair':'read_only','checks'=>[],'issues'=>[],'repairs'=>[]];
        $report['checks']['database']=(string)$wpdb->get_var('SELECT 1')==='1'?'ok':'failed';
        $report['checks']['maintenance_file']=file_exists(ABSPATH.'.maintenance')?'present':'absent';
        $report['checks']['neural_engine']=class_exists('MSWNeural\\Engine')?'loaded':'missing';
        $report['checks']['meta_engine']=class_exists('MSWAE_Core')?'loaded':'missing';
        $report['checks']['selfhealing_plugin']=class_exists('MSW_Self_Heal')?'loaded':'missing';
        $report['checks']['cron_disabled']=defined('DISABLE_WP_CRON') && DISABLE_WP_CRON;
        $previous_report=(array)get_option(self::REPORT,[]);
        $report['checks']['external_cron']=self::external_cron_evidence(
            $source,$previous_report,time(),$report['checks']['cron_disabled']
        );
        $report['checks']['own_cron']=(int)(wp_next_scheduled(self::RUN)?:0);
        if ($report['checks']['database']!=='ok') { $report['issues'][]='database_unavailable'; }
        $log = WP_CONTENT_DIR . '/debug.log';
        if (is_file($log) && is_readable($log) && !is_link($log)) {
            $fh=@fopen($log,'rb');
            if($fh){
                $size=@filesize($log);
                if(is_int($size) && $size>16384)@fseek($fh,-16384,SEEK_END);
                $last=(string)@fread($fh,16384);@fclose($fh);
                $fatal='';
                foreach(array_reverse(preg_split('/\r?\n/', $last)) as $line){
                    if(preg_match('/PHP Fatal error|Uncaught (?:Error|Exception)|Allowed memory size .* exhausted/i',$line)){$fatal=$line;break;}
                }
                $report['checks']['fatal_log_state']=$fatal?'found_in_tail':'none_in_tail';
                if($fatal){
                    $fingerprint=substr(hash('sha256',$fatal),0,16);
                    $report['checks']['fatal_log_fingerprint']=$fingerprint;
                    $prev=(string)get_option('mswdc_last_fatal','');
                    if($prev && !hash_equals($prev,$fingerprint)) $report['issues'][]='new_fatal_in_log';
                    if($repair && $prev!==$fingerprint)update_option('mswdc_last_fatal',$fingerprint,false);
                }
            }
        } else { $report['checks']['fatal_log_state']='not_available'; }
        if ($report['checks']['maintenance_file']==='present') { $report['issues'][]='maintenance_file_present'; }
        if ($report['checks']['cron_disabled'] && !$report['checks']['external_cron']['verified']) { $report['issues'][]='external_host_cron_required'; }
        if ($repair && !$report['checks']['own_cron']) {
            self::ensure_own_cron();
            if (wp_next_scheduled(self::RUN)) { $report['repairs'][]='restored_own_health_tick'; }
        }
        $active=(array)get_option('active_plugins',[]);
        $baseline=(array)get_option(self::BASELINE,[]);
        $deactivated=[];
        foreach ((array)($baseline['active_plugins']??[]) as $path) {
            if (is_string($path) && !in_array($path,$active,true)) { $deactivated[]=sanitize_text_field($path); }
        }
        $report['checks']['previously_active_now_disabled']=$deactivated;
        if ($deactivated) { $report['issues'][]='plugins_differ_from_baseline_review_only'; }
        $paused = function_exists('wp_paused_plugins')?wp_paused_plugins():null;
        $report['checks']['paused_plugins_count']=is_object($paused)&&method_exists($paused,'get_all')?count((array)$paused->get_all()):null;
        if ($report['checks']['paused_plugins_count']) { $report['issues'][]='recovery_mode_review_required'; }
        $updates=get_site_transient('update_plugins');
        $report['checks']['updates_pending']=is_object($updates)&&isset($updates->response)?count((array)$updates->response):null;
        $settings=self::neural_settings();
        $report['checks']['cron_hooks']=[];
        foreach(self::known_hooks() as $hook=>$schedule) {
            $next=wp_next_scheduled($hook);
            $expected=!empty($baseline['neural_cron'][$hook]);
            $registered=(bool)has_action($hook);
            $intended=self::intended($hook,$settings);
            $report['checks']['cron_hooks'][$hook]=['scheduled'=>(bool)$next,'was_scheduled_at_install'=>$expected,'registered_callback'=>$registered,'enabled_by_settings'=>$intended];
            if (!$next && $expected && $registered && $intended) {
                if ($repair && isset(wp_get_schedules()[$schedule])) {
                    $res=wp_schedule_event(time()+120,$schedule,$hook,[],true);
                    if (!is_wp_error($res) && wp_next_scheduled($hook)) {
                        $report['repairs'][]='restored_'.$hook;
                        self::append_event('cron_restored',$hook,'verified');
                        continue;
                    }
                }
                $report['issues'][]='missing_scheduled_'.$hook;
            }
        }
        $report['state']=$report['issues']?'attention':'ok';
        // Read-only diagnostic doesn't mutate stored status or repair events.
        if($repair){
            if ($report['repairs']) self::append_event('safe_repair','wordpress','completed');
            if ($report['issues']) self::append_event('health_issues','wordpress','needs_review');
            update_option(self::REPORT,$report,false);
            self::maybe_notify($report);
        }
        // A complete PHP/host outage requires a separate server-level watchdog.
        return $report;
    }
    private static function maybe_notify($report){
        if($report['state']!=='attention'){update_option('mswdc_consecutive_failures',0,false);return;}
        $count=(int)get_option('mswdc_consecutive_failures',0)+1;
        update_option('mswdc_consecutive_failures',min($count,99),false);
        if($count<3 || get_transient('mswdc_alert_throttle'))return;
        set_transient('mswdc_alert_throttle',1,6*HOUR_IN_SECONDS);
        $codes=array_slice(array_map('sanitize_key',(array)$report['issues']),0,12);
        wp_mail(get_option('admin_email'),'MSW AI Direct Control — diagnostyka wymaga uwagi',
            'Witryna: '.home_url('/').'\nUTC: '.gmdate('c').'\nKody: '.implode(', ',$codes).'\nPanel: '.admin_url('tools.php?page=mswdc-control'));
    }
    public static function cron_run() {
        // If previously installed Self-Healing already works, do not install a second generic monitor.
        self::run(true,'cron');
        if(class_exists('MSWDC_Business'))MSWDC_Business::daily_checkpoint();
    }
    public static function report() { return (array)get_option(self::REPORT,[]); }
    public static function events() { return array_slice((array)get_option(self::EVENTS,[]),-50); }
}
