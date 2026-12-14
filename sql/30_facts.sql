-- Facts: one row per measured thing, cleaned and keyed to the dimensions.

-- National GST by month, with e-way bills alongside.
create or replace table analytics.fact_gst_national as
select
    n.month_start,
    n.gross_gst_cr,
    n.cgst_cr,
    n.sgst_cr,
    n.igst_cr,
    n.cess_cr,
    n.domestic_gross_cr,
    n.imports_igst_cr,
    e.bill_count   as eway_bill_count,
    e.value_cr     as eway_bill_value_cr,
    n.release_date
from landing.gst_national_monthly n
left join landing.eway_bills_monthly e on e.month_start = n.month_start;

-- GST by state or union territory by month.
create or replace table analytics.fact_gst_state as
select
    month_start,
    unit_code,
    gross_cr,
    cgst_cr,
    sgst_cr,
    igst_cr,
    cess_cr,
    release_date
from landing.gst_state_monthly;

-- Every forecast the project has logged, before the number came out.
-- lead_months says how far ahead the forecast looked (0 = the month it was made).
create or replace table analytics.fact_forecast as
select
    row_number() over (order by created_at, scope, model, target_month, horizon, unit_code) as forecast_id,
    scope,
    model,
    coalesce(role, 'unlabelled') as role,
    horizon,
    unit_code,
    series,
    created_at,
    forecast_asof,
    target_month,
    (extract(year from target_month) - extract(year from forecast_asof)) * 12
        + (extract(month from target_month) - extract(month from forecast_asof)) as lead_months,
    point,
    lo80,
    hi80,
    lo95,
    hi95,
    implied_yoy_pct
from landing.forecast_log;

-- Live forecasts compared with the official number once it was published.
-- error = point minus actual. pct_error = error as a percent of the actual.
create or replace table analytics.fact_forecast_score as
select
    scored_at,
    target_month,
    log_file,
    forecast_created_at,
    forecast_asof,
    logged_before_release,
    horizon,
    coalesce(role, 'unlabelled') as role,
    model,
    component,
    unit_code,
    point,
    lo80,
    hi80,
    actual,
    point - actual                                   as error,
    abs(point - actual)                              as abs_error,
    100.0 * (point - actual) / nullif(actual, 0)     as pct_error,
    in80,
    in95
from landing.forecast_scores;

-- The replayed backtest: what each model would have said on the 10th of each month since 2021.
-- Same sign rule as the live scores: error = forecast minus actual.
create or replace table analytics.fact_backtest_error as
select
    series                                              as component,
    unit_code,
    month_start,
    actual,
    forecast,
    lo80,
    hi80,
    forecast - actual                                   as error,
    abs(forecast - actual)                              as abs_error,
    100.0 * (forecast - actual) / nullif(actual, 0)     as pct_error,
    case when actual between lo80 and hi80 then true else false end as in80,
    z_score,
    n_models,
    covid_window,
    flag_bh                                             as flagged_surprise,
    events
from landing.backtest_surprise;
