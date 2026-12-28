-- One row per SKU (impression-only SKUs included, the product mart counts them),
-- plus the Unknown member.
-- GA's category is the shop section a product was shown in, not what it is, so one
-- SKU has several. The SKU gets its most frequent real category: the first folder
-- after Home/, kept only if the seed lists it (template text and brand sections are
-- not categories).

with rows_ as (
    select
        product_sku,
        product_name,
        -- latest day wins; Silver's row key is a fixed tie-break inside a day
        cast(session_date as varchar) || product_key as recency,
        case when product_category like 'Home/%' then split_part(product_category, '/', 2)
             else split_part(product_category, '/', 1) end as raw_category
    from {{ ref('slv_hit_products') }}
),

names as (
    select product_sku, arg_max(product_name, recency) as product_name
    from rows_
    group by product_sku
),

category_counts as (
    select r.product_sku, m.category, count(*) as n
    from rows_ as r
    join {{ ref('product_category_map') }} as m on m.raw_category = r.raw_category
    group by r.product_sku, m.category
),

best_category as (
    select product_sku, category
    from category_counts
    qualify row_number() over (partition by product_sku order by n desc, category) = 1
)

select
    {{ product_key('n.product_sku') }}       as product_key,
    n.product_sku,
    n.product_name,
    coalesce(b.category, 'Unknown')          as product_category
from names as n
left join best_category as b using (product_sku)

union all

select {{ unknown_key() }}, 'Unknown', 'Unknown', 'Unknown'
