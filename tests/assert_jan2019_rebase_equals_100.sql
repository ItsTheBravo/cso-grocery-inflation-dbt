-- Every price series that goes back to 2019 must equal 100 in January 2019 on the January 2019 = 100 scale.
select
    coicop_code,
    month_date,
    cpi_rebased_jan2019
from {{ ref('fct_food_inflation_monthly') }}
where month_date = date '2019-01-01'
  and has_full_2019_history = true
  and (cpi_rebased_jan2019 is null or abs(cpi_rebased_jan2019 - 100.0) > 1e-6)
