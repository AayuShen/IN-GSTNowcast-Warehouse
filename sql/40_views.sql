-- Views: the questions people ask. Power BI and Tableau read these, not the tables underneath.

-- 1. National GST by month with year-on-year growth and rolling totals.
create or replace view analytics.v_national_monthly as
select
    n.month_start,
    d.fiscal_label,
    d.fiscal_month_no,
    d.month_label,
    n.gross_gst_cr,
    n.domestic_gross_cr,
    n.imports_igst_cr,
    n.eway_bill_count,
    p.gross_gst_cr                                              as gross_prev_year_cr,
    100.0 * (n.gross_gst_cr / nullif(p.gross_gst_cr, 0) - 1)    as yoy_pct,
    avg(n.gross_gst_cr) over (
        order by n.month_start rows between 2 preceding and current row
    )                                                           as avg_3m_cr,
    case when count(*) over (
            order by n.month_start rows between 11 preceding and current row
         ) = 12
         then sum(n.gross_gst_cr) over (
            order by n.month_start rows between 11 preceding and current row
         ) end                                                  as trailing_12m_cr
from analytics.fact_gst_national n
join analytics.dim_month d on d.month_start = n.month_start
left join analytics.dim_month dp on dp.year_no = d.year_no - 1 and dp.month_no = d.month_no
left join analytics.fact_gst_national p on p.month_start = dp.month_start;

-- 2. Financial-year totals (April to March) and how many months each year has so far.
create or replace view analytics.v_fiscal_year_totals as
select
    d.fiscal_label,
    d.fy_start_year,
    count(*)                 as months_with_data,
    sum(n.gross_gst_cr)      as gross_gst_cr,
    sum(n.domestic_gross_cr) as domestic_gross_cr,
    sum(n.imports_igst_cr)   as imports_igst_cr
from analytics.fact_gst_national n
join analytics.dim_month d on d.month_start = n.month_start
group by d.fiscal_label, d.fy_start_year;

-- 3. States: growth on the same month last year, rank within the month, share of all states.
create or replace view analytics.v_state_growth as
with joined as (
    select
        s.month_start,
        s.unit_code,
        ds.state_name,
        ds.region,
        ds.is_state,
        s.gross_cr,
        p.gross_cr as gross_prev_year_cr
    from analytics.fact_gst_state s
    join analytics.dim_state ds on ds.unit_code = s.unit_code
    join analytics.dim_month d on d.month_start = s.month_start
    left join analytics.dim_month dp on dp.year_no = d.year_no - 1 and dp.month_no = d.month_no
    left join analytics.fact_gst_state p on p.unit_code = s.unit_code and p.month_start = dp.month_start
),
growth as (
    select
        *,
        case when gross_prev_year_cr > 0
             then 100.0 * (gross_cr / gross_prev_year_cr - 1) end as yoy_pct,
        coalesce(is_state and gross_prev_year_cr >= 100, false) as ranked
    from joined
)
select
    month_start,
    unit_code,
    state_name,
    region,
    is_state,
    gross_cr,
    gross_prev_year_cr,
    yoy_pct,
    ranked     as in_ranking,
    -- rank 1 = fastest growing that month. Only states with at least Rs 100 crore in the same month last year
    -- are ranked: for very small units (Lakshadweep collects a few crore a month) a small change looks like +500%.
    case when ranked then rank() over (partition by month_start, ranked order by yoy_pct desc) end as yoy_rank,
    100.0 * gross_cr / nullif(sum(gross_cr) over (partition by month_start), 0)           as share_of_total_pct
from growth;

-- 4. The newest month: who grew fastest and who grew slowest.
create or replace view analytics.v_state_latest as
select *
from analytics.v_state_growth
where month_start = (select max(month_start) from analytics.fact_gst_state)
  and yoy_rank is not null;

-- 5. Live forecasts against the official number, one row per forecast that has been scored.
create or replace view analytics.v_forecast_vs_actual as
select
    s.target_month,
    d.fiscal_label,
    s.component,
    s.unit_code,
    s.model,
    s.role,
    s.horizon,
    s.forecast_asof,
    s.point                  as forecast,
    s.actual,
    s.error,
    s.pct_error,
    abs(s.pct_error)         as abs_pct_error,
    s.in80,
    s.in95,
    s.logged_before_release
from analytics.fact_forecast_score s
join analytics.dim_month d on d.month_start = s.target_month;

-- 6. Scoreboard: for each model, how far off it is on average, whether it leans high or low,
--    and how often the real number landed inside its 80% band (it should be about 80%).
create or replace view analytics.v_model_scoreboard as
select
    component,
    model,
    role,
    count(*)                                                       as forecasts_scored,
    avg(abs(pct_error))                                            as mean_abs_pct_error,
    avg(pct_error)                                                 as bias_pct,
    100.0 * avg(case when in80 then 1.0 else 0.0 end)              as coverage_80_pct,
    max(abs(pct_error))                                            as worst_abs_pct_error,
    rank() over (partition by component order by avg(abs(pct_error))) as rank_in_component
from analytics.fact_forecast_score
group by component, model, role;

-- 7. Backtest tracker: the same idea over 2021 to now, so there are many months, not one.
create or replace view analytics.v_backtest_tracker as
select
    b.component,
    b.unit_code,
    b.month_start,
    d.fiscal_label,
    b.actual,
    b.forecast,
    b.lo80,
    b.hi80,
    b.error,
    b.pct_error,
    abs(b.pct_error)                                                   as abs_pct_error,
    b.in80,
    b.covid_window,
    b.flagged_surprise,
    avg(abs(b.pct_error)) over (
        partition by b.component, b.unit_code
        order by b.month_start rows between 11 preceding and current row
    )                                                                  as rolling_12m_mape
from analytics.fact_backtest_error b
join analytics.dim_month d on d.month_start = b.month_start;

-- 8. Alerts: months where the actual number fell outside the forecast's own 80% band.
--    An 80% band should miss about 1 month in 5, so a run of alerts means the band is too narrow.
--    severity = 'high' when the miss is also larger than the limit in analytics.alert_threshold.
--    The backtest part leaves out the COVID months, which no model could have seen coming.
create or replace view analytics.v_error_alerts as
select
    'live'              as source,
    s.target_month      as month_start,
    s.component,
    s.unit_code,
    s.model,
    s.role,
    s.pct_error,
    t.max_abs_pct_error as limit_pct,
    case when abs(s.pct_error) > t.max_abs_pct_error then 'high' else 'normal' end as severity
from analytics.fact_forecast_score s
left join analytics.alert_threshold t on t.component = s.component
where not s.in80
union all
select
    'backtest',
    b.month_start,
    b.component,
    b.unit_code,
    'backtest ensemble',
    'main',
    b.pct_error,
    t.max_abs_pct_error,
    case when abs(b.pct_error) > t.max_abs_pct_error then 'high' else 'normal' end
from analytics.fact_backtest_error b
left join analytics.alert_threshold t on t.component = b.component
where not b.covid_window
  and not b.in80;

-- 9. How a forecast for one month changed as the month got closer (revision = new point minus the one before).
create or replace view analytics.v_forecast_ladder as
select
    f.scope,
    f.model,
    f.role,
    f.unit_code,
    f.target_month,
    f.created_at,
    f.lead_months,
    f.point,
    f.lo80,
    f.hi80,
    f.point - lag(f.point) over (
        partition by f.scope, f.model, f.role, f.unit_code, f.target_month
        order by f.created_at
    )                                                    as revision,
    100.0 * (f.point / nullif(lag(f.point) over (
        partition by f.scope, f.model, f.role, f.unit_code, f.target_month
        order by f.created_at
    ), 0) - 1)                                           as revision_pct
from analytics.fact_forecast f;

-- 10. One-row health check: how fresh is each part of the warehouse?
create or replace view analytics.v_data_freshness as
select
    (select max(month_start) from analytics.fact_gst_national)        as latest_national_month,
    (select max(month_start) from analytics.fact_gst_state)           as latest_state_month,
    (select max(created_at)  from analytics.fact_forecast)            as last_forecast_logged_at,
    (select max(target_month) from analytics.fact_forecast)           as furthest_forecast_month,
    (select count(*) from analytics.fact_forecast_score)              as live_forecasts_scored,
    (select count(*) from analytics.fact_forecast)                    as forecasts_logged;
