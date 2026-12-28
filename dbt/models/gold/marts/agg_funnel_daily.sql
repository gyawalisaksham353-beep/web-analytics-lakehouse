-- Sessions reaching each funnel step per day, channel and device. Steps are counted
-- independently: real shoppers skip steps (e.g. add to cart from a list page).

select
    session_date,
    channel_key,
    device_key,
    count(*) filter (where visits = 1)                          as sessions,
    count(*) filter (where reached_product_view)                as sessions_viewed,
    count(*) filter (where reached_cart)                        as sessions_carted,
    count(*) filter (where reached_checkout)                    as sessions_checkout,
    count(*) filter (where reached_purchase)                    as sessions_purchased,
    count(*) filter (where reached_cart and reached_purchase)   as sessions_carted_and_purchased
from {{ ref('fct_sessions') }}
group by session_date, channel_key, device_key
