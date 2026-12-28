-- One row per paid purchase: a hit with an order ID and revenue. Keyed by the hit,
-- because some sessions reuse one order ID for several purchases.

with sessions as (
    select
        session_key,
        {{ visitor_key('full_visitor_id') }}                                                       as visitor_key,
        {{ channel_key('channel_grouping', 'traffic_source', 'traffic_medium', 'campaign', 'keyword', 'ad_content') }} as channel_key,
        {{ device_key('device_category', 'browser', 'operating_system') }}                         as device_key,
        {{ geography_key('continent', 'sub_continent', 'country', 'region', 'metro', 'city') }}    as geography_key
    from {{ ref('slv_sessions') }}
)

select
    h.hit_key                   as transaction_key,
    h.transaction_id,
    h.session_key,
    h.session_date,
    s.visitor_key,
    s.channel_key,
    s.device_key,
    s.geography_key,
    h.transaction_revenue_usd   as revenue_usd,
    h.transaction_tax_usd       as tax_usd,
    h.transaction_shipping_usd  as shipping_usd,
    h.transaction_coupon        as coupon,
    h.product_count
from {{ ref('slv_hits') }} as h
join sessions as s using (session_key)
where h.is_transaction
