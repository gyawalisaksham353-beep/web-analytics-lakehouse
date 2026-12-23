-- Per session, slv_hits must hold every hit GA counted (totals.hits) and exactly
-- one transaction hit per recorded transaction. Returns sessions that differ.

with from_hits as (

    select
        session_key,
        count(*)                              as hits,
        count(*) filter (where is_transaction) as transactions
    from {{ ref('slv_hits') }}
    group by all

)

select
    s.session_key,
    s.hits         as session_hits,
    h.hits         as hit_rows,
    s.transactions as session_transactions,
    h.transactions as transaction_hits
from {{ ref('slv_sessions') }} as s
left join from_hits as h using (session_key)
where s.hits         is distinct from coalesce(h.hits, 0)
   or s.transactions is distinct from coalesce(h.transactions, 0)
