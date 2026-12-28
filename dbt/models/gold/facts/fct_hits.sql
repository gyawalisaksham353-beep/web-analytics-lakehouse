-- One row per hit. Session-level keys come from the session (one row per
-- session_key, so the join cannot multiply hits). Rebuilt one day at a time.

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
    h.hit_key,
    h.session_key,
    h.session_date,
    s.visitor_key,
    s.channel_key,
    s.device_key,
    s.geography_key,
    {{ page_key('h.hostname', 'h.page_path') }}            as page_key,
    {{ ecommerce_action_key('h.ecommerce_action_type') }}  as ecommerce_action_key,
    h.hit_number,
    h.hit_time_ms,
    h.hit_type,
    h.hit_type = 'PAGE'                                    as is_pageview,
    h.is_entrance,
    h.is_exit,
    h.is_interaction
from {{ ref('slv_hits') }} as h
join sessions as s using (session_key)
