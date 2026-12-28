-- One row per device combination seen in Silver, plus the Unknown member.

select
    {{ device_key('device_category', 'browser', 'operating_system') }} as device_key,
    device_category,
    browser,
    operating_system,
    -- GA's flag can differ between sessions of one combination: keep the usual value
    mode(is_mobile) as is_mobile
from {{ ref('slv_sessions') }}
group by device_category, browser, operating_system

union all

select {{ unknown_key() }}, 'Unknown', 'Unknown', 'Unknown', false
