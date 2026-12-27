{#
  A text attribute with GA's "no value" placeholders replaced by 'Unknown'
  (decision 12). Other GA labels such as '(direct)' and '(none)' are kept:
  they carry information.
#}
{% macro clean_label(column) -%}
    case
        when {{ column }} is null
          or trim({{ column }}) = ''
          or {{ column }} in ('(not set)', 'not available in demo dataset')
        then 'Unknown'
        else {{ column }}
    end
{%- endmacro %}
