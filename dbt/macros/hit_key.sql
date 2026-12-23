{# The hit key: one hit (by its number) within one session. #}
{% macro hit_key(session_key, hit_number) -%}
    md5(concat_ws('|', {{ session_key }}, {{ hit_number }}))
{%- endmacro %}
