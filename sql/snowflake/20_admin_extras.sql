-- Snowflake only. Run once in a Snowsight worksheet as the account's admin, after 00_setup.sql.
-- 1. Lets the project role run scheduled tasks (sql/snowflake/30_check_task.sql).
-- 2. Puts a spending cap on the project's warehouse: an email at 75% of 10 credits a month,
--    the warehouse stops taking new work at 100%, and stops at once at 110%.
--    An X-Small warehouse uses 1 credit an hour, and a monthly load takes a few minutes.

use role accountadmin;

grant execute task on account to role gst_loader;

create or replace resource monitor gst_monthly_cap
    with credit_quota = 10
    frequency = monthly
    start_timestamp = immediately
    triggers on 75 percent do notify
             on 100 percent do suspend
             on 110 percent do suspend_immediate;

alter warehouse gst_wh set resource_monitor = gst_monthly_cap;

show resource monitors;
