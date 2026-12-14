-- Landing layer: one table per source file, loaded as it is (only types fixed).
-- Every run drops and rebuilds these tables, so a run can be repeated safely.
-- Written in plain SQL that runs on both DuckDB (local, used by the tests) and Snowflake.

create schema if not exists landing;

create or replace table landing.calendar_month (
    month_start date
);

create or replace table landing.gst_national_monthly (
    month_start       date,
    gross_gst_cr      double,   -- CGST + SGST + IGST, excluding cess, Rs crore
    cgst_cr           double,
    sgst_cr           double,
    igst_cr           double,
    cess_cr           double,
    refunds_cr        double,
    net_cr            double,
    domestic_gross_cr double,
    imports_igst_cr   double,
    release_date      date,
    source            varchar
);

create or replace table landing.gst_state_monthly (
    month_start  date,
    unit_code    varchar,
    state_name   varchar,
    is_state     boolean,
    gross_cr     double,
    cgst_cr      double,
    sgst_cr      double,
    igst_cr      double,
    cess_cr      double,
    release_date date
);

create or replace table landing.eway_bills_monthly (
    month_start date,
    bill_count  bigint,
    value_cr    double
);

create or replace table landing.forecast_log (
    scope          varchar,    -- national, state, sgst or central
    log_file       varchar,
    created_at     timestamp,  -- UTC, when the forecast was written
    forecast_asof  date,
    target_month   date,
    horizon        varchar,
    unit_code      varchar,
    series         varchar,
    model          varchar,
    role           varchar,
    model_version  varchar,
    point          double,
    lo80           double,
    hi80           double,
    lo95           double,
    hi95           double,
    implied_yoy_pct double,
    members_json   varchar
);

create or replace table landing.forecast_scores (
    scored_at              timestamp,
    target_month           date,
    log_file               varchar,
    forecast_created_at    timestamp,
    forecast_asof          date,
    logged_before_release  boolean,
    horizon                varchar,
    role                   varchar,
    model                  varchar,
    model_version          varchar,
    component              varchar,
    unit_code              varchar,
    point                  double,
    lo80                   double,
    hi80                   double,
    lo95                   double,
    hi95                   double,
    actual                 double,
    error                  double,   -- point minus actual
    abs_error              double,
    pct_error              double,   -- error as a percent of actual
    in80                   boolean,
    in95                   boolean,
    actual_source          varchar
);

create or replace table landing.backtest_surprise (
    series        varchar,   -- total, domestic, imports or state
    unit_code     varchar,
    month_start   date,
    actual        double,
    forecast      double,
    lo80          double,
    hi80          double,
    z_score       double,
    n_models      integer,
    covid_window  boolean,
    flag_bh       boolean,   -- flagged as a real surprise after multiple-testing control
    events        varchar
);

create or replace table landing.events (
    event_date    date,
    scope         varchar,
    event_type    varchar,
    applies_to    varchar,
    window_months integer,
    description   varchar,
    source_url    varchar
);

-- A small grouping of states into regions, kept in seeds/state_region.csv (this project's own grouping, not an official one).
create or replace table landing.state_region (
    unit_code varchar,
    region    varchar
);
