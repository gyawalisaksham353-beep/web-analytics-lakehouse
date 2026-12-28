-- Per day, every mart column adds up to the fact it summarises (impressions to Silver).
-- Returns the days and measures that differ.

with checks as (
    select 'sessions' as measure, session_date, count(*) filter (where visits = 1) as expected, 0 as actual from {{ ref('fct_sessions') }} group by session_date
    union all
    select 'sessions', session_date, 0, sum(sessions) from {{ ref('agg_daily_channel') }} group by session_date
    union all
    select 'bounces' as measure, session_date, count(*) filter (where is_bounce) as expected, 0 as actual from {{ ref('fct_sessions') }} group by session_date
    union all
    select 'bounces', session_date, 0, sum(bounces) from {{ ref('agg_daily_channel') }} group by session_date
    union all
    select 'new visits' as measure, session_date, count(*) filter (where is_new_visit) as expected, 0 as actual from {{ ref('fct_sessions') }} group by session_date
    union all
    select 'new visits', session_date, 0, sum(new_visits) from {{ ref('agg_daily_channel') }} group by session_date
    union all
    select 'pageviews' as measure, session_date, sum(pageviews) as expected, 0 as actual from {{ ref('fct_sessions') }} group by session_date
    union all
    select 'pageviews', session_date, 0, sum(pageviews) from {{ ref('agg_daily_channel') }} group by session_date
    union all
    select 'transactions' as measure, session_date, sum(transactions) as expected, 0 as actual from {{ ref('fct_sessions') }} group by session_date
    union all
    select 'transactions', session_date, 0, sum(transactions) from {{ ref('agg_daily_channel') }} group by session_date
    union all
    select 'revenue' as measure, session_date, sum(revenue_usd) as expected, 0 as actual from {{ ref('fct_sessions') }} group by session_date
    union all
    select 'revenue', session_date, 0, sum(revenue_usd) from {{ ref('agg_daily_channel') }} group by session_date
    union all
    select 'funnel sessions' as measure, session_date, count(*) filter (where visits = 1) as expected, 0 as actual from {{ ref('fct_sessions') }} group by session_date
    union all
    select 'funnel sessions', session_date, 0, sum(sessions) from {{ ref('agg_funnel_daily') }} group by session_date
    union all
    select 'funnel viewed' as measure, session_date, count(*) filter (where reached_product_view) as expected, 0 as actual from {{ ref('fct_sessions') }} group by session_date
    union all
    select 'funnel viewed', session_date, 0, sum(sessions_viewed) from {{ ref('agg_funnel_daily') }} group by session_date
    union all
    select 'funnel carted' as measure, session_date, count(*) filter (where reached_cart) as expected, 0 as actual from {{ ref('fct_sessions') }} group by session_date
    union all
    select 'funnel carted', session_date, 0, sum(sessions_carted) from {{ ref('agg_funnel_daily') }} group by session_date
    union all
    select 'funnel checkout' as measure, session_date, count(*) filter (where reached_checkout) as expected, 0 as actual from {{ ref('fct_sessions') }} group by session_date
    union all
    select 'funnel checkout', session_date, 0, sum(sessions_checkout) from {{ ref('agg_funnel_daily') }} group by session_date
    union all
    select 'funnel purchased' as measure, session_date, count(*) filter (where reached_purchase) as expected, 0 as actual from {{ ref('fct_sessions') }} group by session_date
    union all
    select 'funnel purchased', session_date, 0, sum(sessions_purchased) from {{ ref('agg_funnel_daily') }} group by session_date
    union all
    select 'funnel carted and purchased' as measure, session_date, count(*) filter (where reached_cart and reached_purchase) as expected, 0 as actual from {{ ref('fct_sessions') }} group by session_date
    union all
    select 'funnel carted and purchased', session_date, 0, sum(sessions_carted_and_purchased) from {{ ref('agg_funnel_daily') }} group by session_date
    union all
    select 'list clicks' as measure, session_date, count(*) filter (where ecommerce_action_key = {{ ecommerce_action_key("'1'") }}) as expected, 0 as actual from {{ ref('fct_product_events') }} group by session_date
    union all
    select 'list clicks', session_date, 0, sum(list_clicks) from {{ ref('agg_product_daily') }} group by session_date
    union all
    select 'detail views' as measure, session_date, count(*) filter (where ecommerce_action_key = {{ ecommerce_action_key("'2'") }}) as expected, 0 as actual from {{ ref('fct_product_events') }} group by session_date
    union all
    select 'detail views', session_date, 0, sum(detail_views) from {{ ref('agg_product_daily') }} group by session_date
    union all
    select 'add to cart' as measure, session_date, count(*) filter (where ecommerce_action_key = {{ ecommerce_action_key("'3'") }}) as expected, 0 as actual from {{ ref('fct_product_events') }} group by session_date
    union all
    select 'add to cart', session_date, 0, sum(add_to_cart_events) from {{ ref('agg_product_daily') }} group by session_date
    union all
    select 'remove from cart' as measure, session_date, count(*) filter (where ecommerce_action_key = {{ ecommerce_action_key("'4'") }}) as expected, 0 as actual from {{ ref('fct_product_events') }} group by session_date
    union all
    select 'remove from cart', session_date, 0, sum(remove_from_cart_events) from {{ ref('agg_product_daily') }} group by session_date
    union all
    select 'purchase units' as measure, session_date, coalesce(sum(quantity) filter (where ecommerce_action_key = {{ ecommerce_action_key("'6'") }}), 0) as expected, 0 as actual from {{ ref('fct_product_events') }} group by session_date
    union all
    select 'purchase units', session_date, 0, sum(purchase_units) from {{ ref('agg_product_daily') }} group by session_date
    union all
    select 'product revenue' as measure, session_date, coalesce(sum(revenue_usd), 0) as expected, 0 as actual from {{ ref('fct_product_events') }} group by session_date
    union all
    select 'product revenue', session_date, 0, sum(product_revenue_usd) from {{ ref('agg_product_daily') }} group by session_date
    union all
    select 'impressions' as measure, session_date, count(*) filter (where is_impression) as expected, 0 as actual from {{ ref('slv_hit_products') }} group by session_date
    union all
    select 'impressions', session_date, 0, sum(impressions) from {{ ref('agg_product_daily') }} group by session_date
)

select measure, session_date, sum(expected) as expected, sum(actual) as actual
from checks
group by measure, session_date
having sum(expected) is distinct from sum(actual)
