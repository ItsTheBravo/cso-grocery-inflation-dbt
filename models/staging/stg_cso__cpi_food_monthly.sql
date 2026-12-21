with raw as (
    select * from {{ source('raw_cso', 'raw_cso_cpi_food') }}
),

typed as (
    select
        trim(series_code) || '|' || trim(month_code) as cpi_series_month_key,
        trim(cso_table_id) as cso_table_id,
        try_cast(trim(cso_published_updated_utc) as timestamp) as cso_published_updated_utc,
        trim(month_code) as month_code,
        {{ parse_cso_month_date('month_code') }} as month_date,
        trim(series_code) as coicop_code,
        trim(series_label) as coicop_label,
        {{ classify_coicop_level('trim(series_code)') }} as hierarchy_level,
        case
            when trim(series_code) = 'CP00' then 'ALL_ITEMS'
            when trim(series_code) like 'CP012%' then 'NON_ALCOHOLIC_BEVERAGES'
            else 'FOOD'
        end as basket_group,
        try_cast(nullif(trim(cpi_index_raw), '') as double) as cpi_index_dec2023_base,
        try_cast(nullif(trim(cpi_mom_raw), '') as double) as published_mom_pct,
        try_cast(nullif(trim(cpi_yoy_raw), '') as double) as published_yoy_pct,
        _ingested_at_utc
    from raw
)

select *
from typed
where month_date >= date '2018-01-01'
