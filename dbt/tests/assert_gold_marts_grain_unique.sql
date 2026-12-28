-- Each mart has one row per its grain. Returns duplicated grain values.
select 'agg_daily_channel' as mart, session_date, channel_key || '|' || device_key as grain, count(*) as n
from {{ ref('agg_daily_channel') }} group by all having count(*) > 1
union all
select 'agg_funnel_daily', session_date, channel_key || '|' || device_key, count(*)
from {{ ref('agg_funnel_daily') }} group by all having count(*) > 1
union all
select 'agg_product_daily', session_date, product_key, count(*)
from {{ ref('agg_product_daily') }} group by all having count(*) > 1
