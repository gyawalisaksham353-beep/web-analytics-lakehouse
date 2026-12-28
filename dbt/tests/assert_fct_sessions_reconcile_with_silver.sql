-- Per day, fct_sessions must have the same sessions, transactions and revenue as
-- Silver: catches fan-out from the hit joins and lost rows. Returns differing days.

with gold as (
    select session_date, count(*) as sessions, sum(transactions) as transactions, sum(revenue_usd) as revenue_usd
    from {{ ref('fct_sessions') }}
    group by session_date
),

silver as (
    select session_date, count(*) as sessions, sum(transactions) as transactions, sum(total_revenue_usd) as revenue_usd
    from {{ ref('slv_sessions') }}
    group by session_date
)

select *
from silver
full outer join gold using (session_date)
where silver.sessions     is distinct from gold.sessions
   or silver.transactions is distinct from gold.transactions
   or silver.revenue_usd  is distinct from gold.revenue_usd
