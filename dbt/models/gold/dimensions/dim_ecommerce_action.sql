-- GA's 9 product action codes, from a seed. Code 0 is GA's own "Unknown" action,
-- so no extra Unknown member is added.

select
    {{ ecommerce_action_key('action_code') }} as ecommerce_action_key,
    action_code,
    action_name,
    funnel_step
from {{ ref('ecommerce_actions') }}
