-- Data checks. Each block is one check and returns a single number: how many rows break the rule.
-- A hard check must return 0 or the load stops with an error code. A soft check only warns.
-- Syntax: "-- check: <name> [hard|soft]: <what is being tested>" then one select, ending with a semicolon.

-- check: national_month_unique hard: no month appears twice in the national table
select count(*) from (
    select month_start from analytics.fact_gst_national group by month_start having count(*) > 1
) t;

-- check: state_month_unit_unique hard: no state-month pair appears twice
select count(*) from (
    select month_start, unit_code from analytics.fact_gst_state group by month_start, unit_code having count(*) > 1
) t;

-- check: national_parts_add_up hard: CGST + SGST + IGST equals the gross figure (within Rs 0.05 crore of rounding)
select count(*) from analytics.fact_gst_national
where abs(gross_gst_cr - (cgst_cr + sgst_cr + igst_cr)) > 0.05;

-- check: domestic_plus_imports hard: domestic plus imports IGST equals the gross figure (within Rs 0.05 crore)
select count(*) from analytics.fact_gst_national
where domestic_gross_cr is not null
  and abs(gross_gst_cr - (domestic_gross_cr + imports_igst_cr)) > 0.05;

-- check: state_parts_add_up hard: state CGST + SGST + IGST equals its gross figure (within Rs 0.05 crore)
select count(*) from analytics.fact_gst_state
where abs(gross_cr - (cgst_cr + sgst_cr + igst_cr)) > 0.05;

-- check: no_orphan_states hard: every state row has a row in dim_state
select count(*) from analytics.fact_gst_state f
left join analytics.dim_state d on d.unit_code = f.unit_code
where d.unit_code is null;

-- check: months_in_calendar hard: every month used anywhere exists in dim_month
select count(*) from (
    select month_start from analytics.fact_gst_national
    union all select target_month from analytics.fact_forecast
    union all select target_month from analytics.fact_forecast_score
    union all select month_start from analytics.fact_backtest_error
) u
left join analytics.dim_month d on d.month_start = u.month_start
where d.month_start is null;

-- check: scores_logged_before_release hard: every scored forecast was written before the official number came out
select count(*) from analytics.fact_forecast_score
where logged_before_release is distinct from true;

-- check: score_error_matches_log soft: the error computed here equals the error the project stored
select count(*) from landing.forecast_scores
where abs(error - (point - actual)) > 0.01;

-- check: band_order hard: forecast bands are in order (lo95 <= lo80 <= point <= hi80 <= hi95) where all are present
select count(*) from analytics.fact_forecast
where lo95 is not null and hi95 is not null
  and not (lo95 <= lo80 and lo80 <= point and point <= hi80 and hi80 <= hi95);

-- check: forecasts_look_ahead hard: no forecast targets a month before the month it was made in (except the Centre's next-release, see note)
-- Note: the Centre's monthly accounts come out about a month late, so on 4 Dec the next release is for November.
-- That one horizon ('next-release') is allowed to be one month behind. Anything else behind is an error.
select count(*) from analytics.fact_forecast
where (lead_months < 0 and horizon <> 'next-release')
   or (lead_months < -1 and horizon = 'next-release');

-- check: tables_not_empty hard: the main tables all have rows
select count(*) from (
    select 'national' as t, count(*) as n from analytics.fact_gst_national
    union all select 'state', count(*) from analytics.fact_gst_state
    union all select 'forecast', count(*) from analytics.fact_forecast
    union all select 'score', count(*) from analytics.fact_forecast_score
    union all select 'backtest', count(*) from analytics.fact_backtest_error
) c
where n = 0;

-- check: timestamps_in_range hard: logged times fall between 2017 and 2100 (catches a loader reading the wrong time unit)
select count(*) from (
    select created_at as ts from landing.forecast_log
    union all select scored_at from landing.forecast_scores
    union all select forecast_created_at from landing.forecast_scores
) t
where ts is not null and (extract(year from ts) < 2017 or extract(year from ts) > 2100);
