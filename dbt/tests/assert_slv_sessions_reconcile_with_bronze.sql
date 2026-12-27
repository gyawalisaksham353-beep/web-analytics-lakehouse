-- Per day, Silver must keep every session, every transaction and every cent of
-- revenue that Bronze has. Returns the days that differ (none = pass).
-- Dates in the var `held_back_dates` are skipped: the transform DAG kept their
-- old Silver rows on purpose because their new build failed (decision 19).
{% set held_back = var('held_back_dates', []) %}

with bronze as (

    select
        date                                              as session_date,
        count(*)                                          as sessions,
        coalesce(sum(totals.transactions), 0)             as transactions,
        coalesce(sum(totals.totalTransactionRevenue), 0)  as revenue_micros
    from {{ ref('stg_ga__sessions') }}
    group by all

),

silver as (

    select
        session_date,
        count(*)                                          as sessions,
        sum(transactions)                                 as transactions,
        cast(sum(total_revenue_usd) * 1000000 as bigint)  as revenue_micros
    from {{ ref('slv_sessions') }}
    group by all

)

select *
from bronze
full outer join silver using (session_date)
where (bronze.sessions       is distinct from silver.sessions
    or bronze.transactions   is distinct from silver.transactions
    or bronze.revenue_micros is distinct from silver.revenue_micros)
{% if held_back %}
  and session_date not in ({% for d in held_back %}date '{{ d }}'{{ ', ' if not loop.last }}{% endfor %})
{% endif %}
