-- 1. Every product GA listed on a hit is in slv_hit_products (count = product_count).
-- 2. Revenue appears only on purchase rows, and the duplicate copy of a purchase
--    hit carries no quantity or revenue, so sums never double-count a purchase.
--    (Quantity is also present on add-to-cart, checkout and remove rows: units in
--    that action.)
-- Returns the failing rows (none = pass).

with counted as (

    select hit_key, count(*) as product_rows
    from {{ ref('slv_hit_products') }}
    group by all

)

select 'product rows differ from slv_hits.product_count' as problem, h.hit_key
from {{ ref('slv_hits') }} as h
left join counted as c using (hit_key)
where h.product_count is distinct from coalesce(c.product_rows, 0)

union all

select 'revenue on a non-purchase row' as problem, hit_key
from {{ ref('slv_hit_products') }}
where not is_purchase
  and product_revenue_usd <> 0

union all

select 'quantity on the duplicate purchase hit' as problem, hit_key
from {{ ref('slv_hit_products') }}
where ecommerce_action_type = '6'
  and not is_purchase
  and product_quantity <> 0
