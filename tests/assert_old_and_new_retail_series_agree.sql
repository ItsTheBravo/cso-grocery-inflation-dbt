-- Joined at their 2021 averages, the two CSO retail series should still agree where they overlap.
-- 1. Over the whole of 2023, the food sectors must be within 2%, or the comparison with 2019 can't be used. Wider retail
--    is about 8% apart: the mart flags it, and more than 10% fails.
-- 2. Month by month, before seasonal adjustment, supermarkets and all food shops must be within 15% (they're within 9%).
--    If the older dates were a month out, December's peak would land in the wrong month, about 35% out. Specialised shops
--    have a different seasonal pattern in the two series, so they're left out of this part.
with over_2023 as (
    select
        nace_sector_code,
        'whole of 2023' as period,
        series_gap_volume_2023_pct as volume_gap_pct,
        series_gap_value_2023_pct as value_gap_pct,
        case when nace_sector_code in ('4711', 'X1340', 'X1360') then 2.0 else 10.0 end as limit_pct
    from {{ ref('mart_retail_vs_2019_and_2021') }}
),

by_month as (
    select
        c.nace_sector_code,
        c.month_code as period,
        (o.volume_index_unadj_2021base / c.volume_index_unadj - 1.0) * 100.0 as volume_gap_pct,
        (o.value_index_unadj_2021base / c.value_index_unadj - 1.0) * 100.0 as value_gap_pct,
        15.0 as limit_pct
    from {{ ref('stg_cso__rsi_base2021_monthly') }} c
    inner join {{ ref('int_cso__retail_older_series_rescaled') }} o using (nace_sector_code, month_date)
    where c.nace_sector_code in ('4711', 'X1340')
)

select *
from (select * from over_2023 union all select * from by_month)
where coalesce(abs(volume_gap_pct), 999) > limit_pct or coalesce(abs(value_gap_pct), 999) > limit_pct