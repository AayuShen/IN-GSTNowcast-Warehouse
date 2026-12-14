-- Snowflake only. Run this once, in a Snowsight SQL worksheet, as the account's admin user.
-- It makes a small compute warehouse that stops itself after 60 seconds idle (so it uses very few credits),
-- a database, and the two schemas the loader fills. DuckDB does not run this file.

use role accountadmin;

create warehouse if not exists gst_wh
    warehouse_size = 'XSMALL'
    auto_suspend = 60
    auto_resume = true
    initially_suspended = true;

create database if not exists gstnowcast;
create schema if not exists gstnowcast.landing;
create schema if not exists gstnowcast.analytics;

-- Optional: a role just for this project, so scripts do not run as admin.
create role if not exists gst_loader;
grant usage on warehouse gst_wh to role gst_loader;
grant all on database gstnowcast to role gst_loader;
grant all on all schemas in database gstnowcast to role gst_loader;
grant all on future tables in schema gstnowcast.landing to role gst_loader;
grant all on future tables in schema gstnowcast.analytics to role gst_loader;
grant all on future views in schema gstnowcast.analytics to role gst_loader;
-- Replace YOUR_USER with your Snowflake user name, then run this line:
-- grant role gst_loader to user YOUR_USER;
