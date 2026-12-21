-- Since 2019, seasonally adjusted sales in food shops have moved by at most 19% in a month, in March 2020. A move of more
-- than 25% means a wrong figure. The CSO's older table comes without yearly changes to check against, so this covers 2019.
with moves as (
    select
        nace_sector_code,
        month_date,
        value_index_sa_2021base / lag(value_index_sa_2021base) over months - 1.0 as value_move,
        volume_index_sa_2021base / lag(volume_index_sa_2021base) over months - 1.0 as volume_move
    from {{ ref('mart_grocery_price_vs_volume') }}
    where nace_sector_code in ('4711', 'X1340', 'X1360')
    window months as (partition by nace_sector_code order by month_date)
)

select *
from moves
where abs(value_move) > 0.25 or abs(volume_move) > 0.25
