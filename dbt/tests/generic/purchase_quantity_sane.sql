{#
  Warns about purchase rows with more than 1,000 units: purchases have been sane so
  far (largest 850), unlike add-to-cart quantities, so a big one is worth a look.
#}
{% test purchase_quantity_sane(model, column_name) %}

select *
from {{ model }}
where ecommerce_action_key = {{ ecommerce_action_key("'6'") }}
  and {{ column_name }} > 1000

{% endtest %}
