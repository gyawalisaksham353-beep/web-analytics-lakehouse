{#
  A dimension must have exactly one Unknown member: the row facts point to when a
  value is missing. Fails (returns a row) when there are zero or several.
#}
{% test one_unknown_row(model, column_name) %}

select count(*) as unknown_rows
from {{ model }}
where {{ column_name }} = {{ unknown_key() }}
having count(*) <> 1

{% endtest %}
