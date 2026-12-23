{#
  GA stores money as micros (USD x 1,000,000). Convert once, here in Silver;
  no later layer divides again. Missing amounts become 0.
#}
{% macro micros_to_usd(column) -%}
    cast(coalesce({{ column }}, 0) / 1000000 as decimal(18, 6))
{%- endmacro %}
