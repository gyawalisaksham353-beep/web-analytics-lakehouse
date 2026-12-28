{#
  Surrogate keys of the Gold dimensions: md5 of the business key, like session_key.
  The same input always gives the same key, so facts compute their keys from their own
  columns and never read a dimension. Facts and dimensions must use these macros only.
#}
{% macro unknown_key() -%}
    md5('Unknown')
{%- endmacro %}

{% macro channel_key(grouping, source, medium, campaign, keyword, ad_content) -%}
    md5(concat_ws('|', {{ grouping }}, {{ source }}, {{ medium }}, {{ campaign }}, {{ keyword }}, {{ ad_content }}))
{%- endmacro %}

{% macro device_key(category, browser, os) -%}
    md5(concat_ws('|', {{ category }}, {{ browser }}, {{ os }}))
{%- endmacro %}

{% macro geography_key(continent, sub_continent, country, region, metro, city) -%}
    md5(concat_ws('|', {{ continent }}, {{ sub_continent }}, {{ country }}, {{ region }}, {{ metro }}, {{ city }}))
{%- endmacro %}

{% macro visitor_key(full_visitor_id) -%}
    md5({{ full_visitor_id }})
{%- endmacro %}

{# A page is its path without the query string: /a?b=1 and /a are one page. #}
{% macro page_path_clean(page_path) -%}
    split_part({{ page_path }}, '?', 1)
{%- endmacro %}

{% macro page_key(hostname, page_path) -%}
    md5(concat_ws('|', {{ hostname }}, {{ page_path_clean(page_path) }}))
{%- endmacro %}

{% macro product_key(sku) -%}
    md5({{ sku }})
{%- endmacro %}

{% macro ecommerce_action_key(action_code) -%}
    md5(cast({{ action_code }} as varchar))
{%- endmacro %}
