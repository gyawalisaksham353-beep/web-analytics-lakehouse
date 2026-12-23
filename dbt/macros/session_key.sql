{#
  The session key: one GA session on one date. visit_id alone repeats across
  visitors, and a visit crossing midnight is two sessions (one per date).
#}
{% macro session_key(full_visitor_id, visit_id, session_date) -%}
    md5(concat_ws('|', {{ full_visitor_id }}, {{ visit_id }}, {{ session_date }}))
{%- endmacro %}
