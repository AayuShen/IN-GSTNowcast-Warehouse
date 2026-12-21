-- Queries behind the screenshots in docs/snowflake-run.md. Run them in a Snowsight worksheet.
-- The data checks screenshot runs the 13 checks from sql/90_checks.sql as one query, joined with "union all".
use role gst_loader;
use warehouse gst_wh;

-- Every table in the warehouse, with its row count (landing = raw files, analytics = star schema)
select table_schema, table_name, row_count, round(bytes / 1024, 1) as size_kb, last_altered
from gstnowcast.information_schema.tables
where table_schema in ('LANDING', 'ANALYTICS') and table_type = 'BASE TABLE'
order by table_schema, table_name;

-- Backtest accuracy by part, COVID months left out
select component as part,
       count(*) as months_tested,
       round(avg(abs_pct_error), 2) as avg_miss_pct,
       round(100 * avg(iff(in80, 1, 0)), 1) as inside_80_band_pct
from gstnowcast.analytics.v_backtest_tracker
where not covid_window and lo80 is not null
group by component
order by avg_miss_pct;

-- Monthly gross GST collections (Rs crore); shown as a bar chart in Snowsight
select month_start, gross_gst_cr, avg_3m_cr
from gstnowcast.analytics.v_national_monthly
where month_start >= '2021-04-01'
order by month_start;

-- Fastest-growing states in the latest month (year-on-year)
select yoy_rank, state_name, region, month_start,
       round(gross_cr, 0) as gross_cr, round(yoy_pct, 1) as yoy_pct, round(share_of_total_pct, 2) as share_pct
from gstnowcast.analytics.v_state_latest
where in_ranking
order by yoy_rank
limit 10;

-- Live forecast scoreboard: how each model did once the real number came out
select component, model, role, forecasts_scored,
       round(mean_abs_pct_error, 2) as avg_miss_pct, round(bias_pct, 2) as bias_pct,
       round(coverage_80_pct, 1) as inside_80_band_pct, rank_in_component
from gstnowcast.analytics.v_model_scoreboard
order by component, rank_in_component;

-- The Python loader's bulk loads (write_pandas -> COPY INTO), one per landing table, times in IST
select to_char(convert_timezone('Asia/Kolkata', start_time), 'YYYY-MM-DD HH24:MI:SS') as start_ist,
       regexp_substr(query_text, 'LANDING\\.[A-Z_]+', 1, 1, 'i') as loaded_table,
       role_name, warehouse_name, execution_status, rows_produced, round(total_elapsed_time / 1000, 1) as seconds
from table(gstnowcast.information_schema.query_history(result_limit => 10000))
where query_text ilike 'COPY INTO%' and query_text ilike '%LANDING%'
order by start_time desc
limit 9;

-- Power BI Desktop refreshing the report straight from Snowflake: one read per warehouse view (times in IST)
select to_char(convert_timezone('Asia/Kolkata', start_time), 'YYYY-MM-DD HH24:MI:SS') as start_ist,
       regexp_substr(query_text, '"ANALYTICS"\\."(V_[A-Z_]+)"', 1, 1, 'e', 1) as view_read,
       role_name, warehouse_name, execution_status, rows_produced
from table(gstnowcast.information_schema.query_history(dateadd('hour', -3, current_timestamp()), result_limit => 1000))
where query_text ilike 'select "%' and query_text ilike '%"GSTNOWCAST"."ANALYTICS"%'
qualify row_number() over (partition by view_read order by start_time desc) = 1
order by view_read;

-- 9. Spending cap: the project warehouse and its resource monitor (run as the admin)
use role accountadmin;
show resource monitors like 'GST_MONTHLY_CAP';
set rm = last_query_id();
show warehouses like 'GST_WH';
select w."name" as warehouse, w."resource_monitor", r."credit_quota", r."used_credits", r."notify_at", r."suspend_at", r."suspend_immediately_at"
from table(result_scan(last_query_id())) w join table(result_scan($rm)) r on r."name" = w."resource_monitor";

-- 10. The checks task, its schedule and its first run
use role gst_loader;
use database gstnowcast;
show tasks like 'GST_MONTHLY_CHECKS' in schema gstnowcast.analytics;
select t."name" as task, t."state" as task_state, t."schedule", t."warehouse", h.state as last_run,
       to_char(convert_timezone('Asia/Kolkata', h.completed_time), 'YYYY-MM-DD HH24:MI:SS') as last_run_ist
from table(result_scan(last_query_id())) t
cross join table(information_schema.task_history(task_name => 'GST_MONTHLY_CHECKS')) h;

-- 11. What the task stored
select to_char(convert_timezone('Asia/Kolkata', checked_at), 'YYYY-MM-DD HH24:MI:SS') as checked_ist, data_check, kind, rows_breaking_rule
from gstnowcast.analytics.check_history
order by checked_at desc, data_check;

-- 12. The clone and Time Travel steps
select step_no, step, result, sql_run
from gstnowcast.analytics_dev.restore_log
order by step_no;
