-- One row per GA session per date. Rebuilt one day at a time (microbatch): dbt
-- filters both Silver inputs to the day being built.
-- Hits are reduced to one row per session before the join, so session totals are
-- never multiplied (fan-out).

with hit_summary as (
    select
        session_key,
        -- the entrance hit's page; at most one per session in this data
        any_value({{ page_key('hostname', 'page_path') }}) filter (where is_entrance) as landing_page_key,
        bool_or(ecommerce_action_type = '2') as reached_product_view,
        bool_or(ecommerce_action_type = '3') as reached_cart,
        bool_or(ecommerce_action_type = '5') as reached_checkout,
        bool_or(is_transaction)              as reached_purchase
    from {{ ref('slv_hits') }}
    group by session_key
)

select
    s.session_key,
    s.session_date,
    {{ visitor_key('s.full_visitor_id') }}                                                         as visitor_key,
    {{ channel_key('s.channel_grouping', 's.traffic_source', 's.traffic_medium', 's.campaign', 's.keyword', 's.ad_content') }} as channel_key,
    {{ device_key('s.device_category', 's.browser', 's.operating_system') }}                       as device_key,
    {{ geography_key('s.continent', 's.sub_continent', 's.country', 's.region', 's.metro', 's.city') }} as geography_key,
    coalesce(h.landing_page_key, {{ unknown_key() }})                                              as landing_page_key,
    s.visits,
    s.hits,
    s.pageviews,
    s.time_on_site_seconds,
    s.bounces = 1                                   as is_bounce,
    s.new_visits = 1                                as is_new_visit,
    s.transactions,
    s.total_revenue_usd                             as revenue_usd,
    coalesce(h.reached_product_view, false)         as reached_product_view,
    coalesce(h.reached_cart, false)                 as reached_cart,
    coalesce(h.reached_checkout, false)             as reached_checkout,
    coalesce(h.reached_purchase, false)             as reached_purchase
from {{ ref('slv_sessions') }} as s
left join hit_summary as h using (session_key)
