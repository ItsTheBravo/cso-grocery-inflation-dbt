-- Every price series with 2021 data must have all 12 months of 2021, and average 100 on the 2021 = 100 scale.
select
    coicop_code,
    count(*) as months_in_2021,
    avg(cpi_rebased_avg2021) as mean_2021_rebased
from {{ ref('fct_food_inflation_monthly') }}
where month_date between date '2021-01-01' and date '2021-12-01'
group by coicop_code
having count(*) <> 12 or abs(avg(cpi_rebased_avg2021) - 100.0) > 0.01
