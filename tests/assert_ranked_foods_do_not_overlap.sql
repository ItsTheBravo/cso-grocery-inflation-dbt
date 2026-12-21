-- A ranked food must not contain another ranked food, or the same price rise would be counted twice.
select
    broad.coicop_code as broader_item,
    narrow.coicop_code as item_inside_it
from {{ ref('mart_food_category_surge_ranking') }} broad
inner join {{ ref('mart_food_category_surge_ranking') }} narrow
    on starts_with(narrow.coicop_code, broad.coicop_code)
    and narrow.coicop_code <> broad.coicop_code
where broad.rank_within_leaf_items is not null
  and narrow.rank_within_leaf_items is not null
