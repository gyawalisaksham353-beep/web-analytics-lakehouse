-- Product activity per day and product. Impressions are not in fct_product_events
-- (shown is not viewed), so they are counted from Silver here.
-- Add to cart is counted in rows: typed-in quantities there are unreliable.

with events as (
    select
        session_date,
        product_key,
        count(*) filter (where ecommerce_action_key = {{ ecommerce_action_key("'1'") }}) as list_clicks,
        count(*) filter (where ecommerce_action_key = {{ ecommerce_action_key("'2'") }}) as detail_views,
        count(*) filter (where ecommerce_action_key = {{ ecommerce_action_key("'3'") }}) as add_to_cart_events,
        count(*) filter (where ecommerce_action_key = {{ ecommerce_action_key("'4'") }}) as remove_from_cart_events,
        sum(quantity) filter (where ecommerce_action_key = {{ ecommerce_action_key("'6'") }}) as purchase_units,
        sum(revenue_usd)                                                                 as product_revenue_usd
    from {{ ref('fct_product_events') }}
    group by session_date, product_key
),

impressions as (
    select session_date, {{ product_key('product_sku') }} as product_key, count(*) as impressions
    from {{ ref('slv_hit_products') }}
    where is_impression
    group by session_date, product_sku
)

select
    session_date,
    product_key,
    coalesce(i.impressions, 0)              as impressions,
    coalesce(e.list_clicks, 0)              as list_clicks,
    coalesce(e.detail_views, 0)             as detail_views,
    coalesce(e.add_to_cart_events, 0)       as add_to_cart_events,
    coalesce(e.remove_from_cart_events, 0)  as remove_from_cart_events,
    coalesce(e.purchase_units, 0)           as purchase_units,
    coalesce(e.product_revenue_usd, 0)      as product_revenue_usd
from events as e
full outer join impressions as i using (session_date, product_key)
