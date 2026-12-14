-- Dimensions: the small descriptive tables the facts point to.

create schema if not exists analytics;

-- One row per calendar month, with the Indian financial year (April to March).
create or replace table analytics.dim_month as
with base as (
    select
        month_start,
        extract(year from month_start)  as year_no,
        extract(month from month_start) as month_no
    from landing.calendar_month
),
fy as (
    select
        month_start,
        year_no,
        month_no,
        case when month_no >= 4 then year_no else year_no - 1 end as fy_start_year
    from base
)
select
    month_start,
    year_no,
    month_no,
    fy_start_year,
    'FY ' || cast(fy_start_year as varchar) || '-' || right(cast(fy_start_year + 1 as varchar), 2) as fiscal_label,
    mod(month_no + 8, 12) + 1                                  as fiscal_month_no,
    floor(mod(month_no + 8, 12) / 3) + 1                       as fiscal_quarter,
    case month_no
        when 1 then 'Jan' when 2 then 'Feb' when 3 then 'Mar' when 4 then 'Apr'
        when 5 then 'May' when 6 then 'Jun' when 7 then 'Jul' when 8 then 'Aug'
        when 9 then 'Sep' when 10 then 'Oct' when 11 then 'Nov' else 'Dec'
    end || ' ' || cast(year_no as varchar)                     as month_label
from fy;

-- One row per state or union territory unit used in the state data.
create or replace table analytics.dim_state as
select
    s.unit_code,
    max(s.state_name)                                   as state_name,
    max(case when s.is_state then 1 else 0 end) = 1      as is_state,
    coalesce(max(r.region), 'Unassigned')               as region
from landing.gst_state_monthly s
left join landing.state_region r on r.unit_code = s.unit_code
group by s.unit_code;

-- One row per model the project has logged, with how much it has done so far.
create or replace table analytics.dim_model as
select
    scope,
    model,
    coalesce(role, 'unlabelled')    as role,
    case
        when model like 'state%'  then 'State'
        when model like 'sgst%'   then 'SGST after settlement'
        when model like 'central%' then 'Centre taxes'
        when model like 'split%'  then 'National, split'
        else 'National'
    end                             as model_family,
    count(*)                        as forecasts_logged,
    min(created_at)                 as first_logged_at,
    max(created_at)                 as last_logged_at
from landing.forecast_log
group by scope, model, coalesce(role, 'unlabelled');

-- Alert limits: how large a forecast miss (in percent of the actual) is worth a look.
-- These are starting values, not facts about the economy. Change them here.
create or replace table analytics.alert_threshold as
select * from (
    values
        ('gross',     3.0),
        ('domestic',  3.0),
        ('imports',   5.0),
        ('total',     3.0),
        ('state',    10.0),
        ('sgst_post',10.0)
) as t(component, max_abs_pct_error);
