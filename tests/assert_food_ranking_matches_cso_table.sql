-- Works out both food rankings again, straight from CPM24 and without using the mart, not even for the list of foods:
--   which foods: the most detailed items, with a price in every month from January 2019
--   ranking 1: the rise from January 2019 to the latest month
--   ranking 2: the rise from the 2019 average to the average of the latest 12 months
-- The mart must rank the same foods, with the same rises, in the same places.
with prices as (
    select coicop_code, month_date, cpi_index_dec2023_base as price_index
    from {{ ref('stg_cso__cpi_food_monthly') }}
    where coicop_code <> 'CP00' and month_date >= date '2019-01-01' and cpi_index_dec2023_base is not null
),

codes as (
    select distinct coicop_code from prices
),

latest as (
    select max(month_date) as latest_month from prices
),

foods as (
    select
        p.coicop_code,
        max(p.price_index) filter (where p.month_date = date '2019-01-01') as january_2019,
        max(p.price_index) filter (where p.month_date = l.latest_month) as latest_price,
        avg(p.price_index) filter (where year(p.month_date) = 2019) as average_2019,
        avg(p.price_index) filter (where p.month_date > l.latest_month - interval 12 month) as average_latest_year
    from prices p
    cross join latest l
    where not exists (
        select 1 from codes c where starts_with(c.coicop_code, p.coicop_code) and c.coicop_code <> p.coicop_code
    )
    group by p.coicop_code, l.latest_month
    having count(*) = date_diff('month', date '2019-01-01', l.latest_month) + 1
),

rises as (
    select
        coicop_code,
        round((latest_price / january_2019 - 1.0) * 100.0, 2) as rise,
        round((average_latest_year / average_2019 - 1.0) * 100.0, 2) as rise_on_yearly_averages
    from foods
),

expected as (
    select
        *,
        row_number() over (order by rise desc, coicop_code) as place,
        row_number() over (order by rise_on_yearly_averages desc, coicop_code) as place_on_yearly_averages
    from rises
),

ranked as (
    select *
    from {{ ref('mart_food_category_surge_ranking') }}
    where rank_within_leaf_items is not null
)

select
    coalesce(e.coicop_code, r.coicop_code) as coicop_code,
    e.rise,
    r.cum_inflation_jan2019_to_latest_pct,
    e.place,
    r.rank_within_leaf_items,
    e.place_on_yearly_averages,
    r.rank_within_leaf_items_on_yearly_avg
from expected e
full outer join ranked r using (coicop_code)
where coalesce(abs(e.rise - r.cum_inflation_jan2019_to_latest_pct), 999) > 0.011
   or coalesce(abs(e.rise_on_yearly_averages - r.change_2019_avg_to_latest_year_avg_pct), 999) > 0.011
   or e.place is distinct from r.rank_within_leaf_items
   or e.place_on_yearly_averages is distinct from r.rank_within_leaf_items_on_yearly_avg
