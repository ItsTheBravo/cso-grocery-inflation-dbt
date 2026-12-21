{% test index_in_range(model, column_name, low, high) %}

-- An index near 100 can't sensibly be outside this range, so a misplaced decimal point is caught here.
select {{ column_name }}
from {{ model }}
where {{ column_name }} is null
   or {{ column_name }} not between {{ low }} and {{ high }}

{% endtest %}
