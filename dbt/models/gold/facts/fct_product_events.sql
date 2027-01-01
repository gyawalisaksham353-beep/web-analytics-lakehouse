-- One row per product in one product action. Left out:
--   * list impressions: being shown in a list is not a view or a sale;
--   * the duplicate purchase copy: GA records each purchase on two hits and the copy
--     repeats the products with 0 units and no revenue, which would double every
--     count of Purchase rows.

with sessions as (
    select
        session_key,
        {{ visitor_key('full_visitor_id') }}                                                       as visitor_key,
        {{ channel_key('channel_grouping', 'traffic_source', 'traffic_medium', 'campaign', 'keyword', 'ad_content') }} as channel_key,
        {{ device_key('device_category', 'browser', 'operating_system') }}                         as device_key,
        {{ geography_key('continent', 'sub_continent', 'country', 'region', 'metro', 'city') }}    as geography_key
    from {{ ref('slv_sessions') }}
),

hits as (
    select hit_key, {{ page_key('hostname', 'page_path') }} as page_key
    from {{ ref('slv_hits') }}
)

select
    p.product_key                                          as product_event_key,
    p.hit_key,
    p.session_key,
    p.session_date,
    s.visitor_key,
    s.channel_key,
    s.device_key,
    s.geography_key,
    {{ product_key('p.product_sku') }}                     as product_key,
    {{ ecommerce_action_key('p.ecommerce_action_type') }}  as ecommerce_action_key,
    cast(p.ecommerce_action_type as varchar)               as ecommerce_action_code,  -- lets Ossie metrics filter by action
    h.page_key,
    p.product_category                                     as list_category,
    p.product_quantity                                     as quantity,
    p.product_price_usd                                    as price_usd,
    p.product_revenue_usd                                  as revenue_usd
from {{ ref('slv_hit_products') }} as p
join sessions as s using (session_key)
join hits as h using (hit_key)
where not p.is_impression
  and not (p.ecommerce_action = 'Purchase' and not p.is_purchase)
