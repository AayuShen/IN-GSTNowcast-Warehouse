-- Written by `python -m warehouse.snowflake_features write-sql`. Edit sql/90_checks.sql, not this file.
-- Snowflake only. A Task that runs the data checks inside Snowflake each month and keeps the results.
-- Needs: grant execute task on account to role gst_loader (sql/snowflake/20_admin_extras.sql).

use role gst_loader;
use database gstnowcast;

create table if not exists analytics.check_history (
    checked_at timestamp_ltz,
    data_check varchar,
    kind varchar,
    rows_breaking_rule number
);

create or replace task analytics.gst_monthly_checks
    warehouse = gst_wh
    schedule = 'USING CRON 0 9 3 * * Asia/Kolkata'
    comment = 'Runs the data checks from sql/90_checks.sql and keeps the results in analytics.check_history'
as
insert into analytics.check_history
select current_timestamp(), data_check, kind, rows_breaking_rule from (
    select 'national_month_unique' as data_check, 'hard' as kind, (select count(*) from ( select month_start from analytics.fact_gst_national group by month_start having count(*) > 1 ) t) as rows_breaking_rule
    union all select 'state_month_unit_unique' as data_check, 'hard' as kind, (select count(*) from ( select month_start, unit_code from analytics.fact_gst_state group by month_start, unit_code having count(*) > 1 ) t) as rows_breaking_rule
    union all select 'national_parts_add_up' as data_check, 'hard' as kind, (select count(*) from analytics.fact_gst_national where abs(gross_gst_cr - (cgst_cr + sgst_cr + igst_cr)) > 0.05) as rows_breaking_rule
    union all select 'domestic_plus_imports' as data_check, 'hard' as kind, (select count(*) from analytics.fact_gst_national where domestic_gross_cr is not null and abs(gross_gst_cr - (domestic_gross_cr + imports_igst_cr)) > 0.05) as rows_breaking_rule
    union all select 'state_parts_add_up' as data_check, 'hard' as kind, (select count(*) from analytics.fact_gst_state where abs(gross_cr - (cgst_cr + sgst_cr + igst_cr)) > 0.05) as rows_breaking_rule
    union all select 'no_orphan_states' as data_check, 'hard' as kind, (select count(*) from analytics.fact_gst_state f left join analytics.dim_state d on d.unit_code = f.unit_code where d.unit_code is null) as rows_breaking_rule
    union all select 'months_in_calendar' as data_check, 'hard' as kind, (select count(*) from ( select month_start from analytics.fact_gst_national union all select target_month from analytics.fact_forecast union all select target_month from analytics.fact_forecast_score union all select month_start from analytics.fact_backtest_error ) u left join analytics.dim_month d on d.month_start = u.month_start where d.month_start is null) as rows_breaking_rule
    union all select 'scores_logged_before_release' as data_check, 'hard' as kind, (select count(*) from analytics.fact_forecast_score where logged_before_release is distinct from true) as rows_breaking_rule
    union all select 'score_error_matches_log' as data_check, 'soft' as kind, (select count(*) from landing.forecast_scores where abs(error - (point - actual)) > 0.01) as rows_breaking_rule
    union all select 'band_order' as data_check, 'hard' as kind, (select count(*) from analytics.fact_forecast where lo95 is not null and hi95 is not null and not (lo95 <= lo80 and lo80 <= point and point <= hi80 and hi80 <= hi95)) as rows_breaking_rule
    union all select 'forecasts_look_ahead' as data_check, 'hard' as kind, (select count(*) from analytics.fact_forecast where (lead_months < 0 and horizon <> 'next-release') or (lead_months < -1 and horizon = 'next-release')) as rows_breaking_rule
    union all select 'tables_not_empty' as data_check, 'hard' as kind, (select count(*) from ( select 'national' as t, count(*) as n from analytics.fact_gst_national union all select 'state', count(*) from analytics.fact_gst_state union all select 'forecast', count(*) from analytics.fact_forecast union all select 'score', count(*) from analytics.fact_forecast_score union all select 'backtest', count(*) from analytics.fact_backtest_error ) c where n = 0) as rows_breaking_rule
    union all select 'timestamps_in_range' as data_check, 'hard' as kind, (select count(*) from ( select created_at as ts from landing.forecast_log union all select scored_at from landing.forecast_scores union all select forecast_created_at from landing.forecast_scores ) t where ts is not null and (extract(year from ts) < 2017 or extract(year from ts) > 2100)) as rows_breaking_rule
);

-- A new task starts suspended; this turns the schedule on.
alter task analytics.gst_monthly_checks resume;
