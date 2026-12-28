-- Per day, the row counts of the hit, transaction and product event facts must match
-- Silver under the facts' own rules. Purchase rows are also checked against a signal
-- the model does not use: a real purchase row carries units, the duplicate copy never
-- does. Returns differing days.

with silver as (
    select
        h.session_date,
        count(*)                                as hits,
        count(*) filter (where h.is_transaction) as transactions
    from {{ ref('slv_hits') }} as h
    group by h.session_date
),

silver_products as (
    select
        session_date,
        count(*) filter (
            where not is_impression
              and not (ecommerce_action = 'Purchase' and not is_purchase)  -- duplicate purchase copy
        ) as product_events,
        count(*) filter (where ecommerce_action = 'Purchase' and product_quantity > 0) as purchases
    from {{ ref('slv_hit_products') }}
    group by session_date
),

gold as (
    select
        d.date as session_date,
        (select count(*) from {{ ref('fct_hits') }} f where f.session_date = d.date)           as hits,
        (select count(*) from {{ ref('fct_transactions') }} f where f.session_date = d.date)   as transactions,
        (select count(*) from {{ ref('fct_product_events') }} f where f.session_date = d.date) as product_events,
        (select count(*) from {{ ref('fct_product_events') }} f
          where f.session_date = d.date and f.ecommerce_action_key = {{ ecommerce_action_key("'6'") }}) as purchases
    from {{ ref('dim_date') }} as d
)

select *
from gold
left join silver using (session_date)
left join silver_products using (session_date)
where gold.hits           is distinct from coalesce(silver.hits, 0)
   or gold.transactions   is distinct from coalesce(silver.transactions, 0)
   or gold.product_events is distinct from coalesce(silver_products.product_events, 0)
   or gold.purchases      is distinct from coalesce(silver_products.purchases, 0)
