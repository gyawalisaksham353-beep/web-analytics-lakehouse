-- Traffic and sales per day, channel and device. Only additive values.

select
    session_date,
    channel_key,
    device_key,
    count(*) filter (where visits = 1)      as sessions,
    count(*) filter (where is_bounce)       as bounces,
    count(*) filter (where is_new_visit)    as new_visits,
    sum(pageviews)                          as pageviews,
    sum(transactions)                       as transactions,
    sum(revenue_usd)                        as revenue_usd
from {{ ref('fct_sessions') }}
group by session_date, channel_key, device_key
