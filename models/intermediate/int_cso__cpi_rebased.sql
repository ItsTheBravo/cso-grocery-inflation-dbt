with stg as (
    select * from {{ ref('stg_cso__cpi_food_monthly') }}
),

distinct_codes as (
    select distinct coicop_code from stg
),

leaf_flags as (
    select
        c1.coicop_code,
        not exists (
            select 1
            from distinct_codes c2
            where c2.coicop_code like c1.coicop_code || '%'
              and c2.coicop_code <> c1.coicop_code
              and c1.coicop_code <> 'CP00'
        ) and c1.coicop_code <> 'CP00' as is_leaf_food_item
    from distinct_codes c1
),

expected_window as (
    select
        max(month_date) as max_cube_month_date,
        date_diff('month', date '2019-01-01', max(month_date)) + 1 as expected_months_since_2019
    from stg
    where month_date >= date '2019-01-01'
      and cpi_index_dec2023_base is not null
),

base_anchors as (
    select
        coicop_code,
        min(case when cpi_index_dec2023_base is not null then month_date end) as first_populated_month,
        max(case when cpi_index_dec2023_base is not null then month_date end) as latest_populated_month,
        count(case when month_date >= date '2019-01-01' and cpi_index_dec2023_base is not null then 1 end) as populated_months_since_2019,
        max(case when month_date = date '2019-01-01' then cpi_index_dec2023_base end) as base_jan2019_index,
        avg(case when month_date between date '2021-01-01' and date '2021-12-01' then cpi_index_dec2023_base end) as base_avg2021_index,
        max(case when month_date = date '2021-12-01' then cpi_index_dec2023_base end) as base_dec2021_index,
        max(case when month_date = date '2023-12-01' then cpi_index_dec2023_base end) as base_dec2023_index
    from stg
    group by coicop_code
),

lagged as (
    select
        s.*,
        lf.is_leaf_food_item,
        b.first_populated_month,
        (
            b.base_jan2019_index is not null
            and b.latest_populated_month = w.max_cube_month_date
            and b.populated_months_since_2019 = w.expected_months_since_2019
        ) as has_full_2019_history,
        b.base_jan2019_index,
        b.base_avg2021_index,
        b.base_dec2021_index,
        b.base_dec2023_index,
        lag(s.cpi_index_dec2023_base, 1) over (partition by s.coicop_code order by s.month_date) as prev_month_index,
        lag(s.cpi_index_dec2023_base, 12) over (partition by s.coicop_code order by s.month_date) as prev_year_index
    from stg s
    inner join leaf_flags lf using (coicop_code)
    inner join base_anchors b using (coicop_code)
    cross join expected_window w
)

select
    cpi_series_month_key,
    cso_table_id,
    cso_published_updated_utc,
    month_code,
    month_date,
    coicop_code,
    coicop_label,
    hierarchy_level,
    basket_group,
    is_leaf_food_item,
    first_populated_month,
    has_full_2019_history,
    cpi_index_dec2023_base,
    case
        when base_jan2019_index > 0 and cpi_index_dec2023_base is not null
        then cpi_index_dec2023_base * 100.0 / base_jan2019_index
    end as cpi_rebased_jan2019,
    case
        when base_avg2021_index > 0 and cpi_index_dec2023_base is not null
        then cpi_index_dec2023_base * 100.0 / base_avg2021_index
    end as cpi_rebased_avg2021,
    published_mom_pct,
    published_yoy_pct,
    case
        when prev_month_index > 0 and cpi_index_dec2023_base is not null
        then round((cpi_index_dec2023_base / prev_month_index - 1.0) * 100.0, 2)
    end as computed_mom_pct,
    case
        when prev_year_index > 0 and cpi_index_dec2023_base is not null
        then round((cpi_index_dec2023_base / prev_year_index - 1.0) * 100.0, 2)
    end as computed_yoy_pct,
    _ingested_at_utc
from lagged
where month_date >= date '2019-01-01'
