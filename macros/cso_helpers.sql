{% macro parse_cso_month_date(month_code_col) -%}
    make_date(
        cast(substr(trim({{ month_code_col }}), 1, 4) as integer),
        cast(substr(trim({{ month_code_col }}), 5, 2) as integer),
        1
    )
{%- endmacro %}

{% macro classify_coicop_level(series_code_col) -%}
    case
        when {{ series_code_col }} = 'CP00' then 'ALL_ITEMS'
        when {{ series_code_col }} = 'CP01' then 'DIVISION_2D'
        when length({{ series_code_col }}) = 5 then 'GROUP_3D'
        when length({{ series_code_col }}) = 6 then 'CLASS_4D'
        when length({{ series_code_col }}) = 7 then 'SUBCLASS_5D'
        else 'ITEM_6D'
    end
{%- endmacro %}

{#- Averages exact decimals, so the last digit doesn't depend on the order the rows are added up in. -#}
{% macro exact_average(column, condition) -%}
    cast(
        cast(sum(cast({{ column }} as decimal(18, 4))) filter (where {{ condition }}) as double)
        / count({{ column }}) filter (where {{ condition }})
        as decimal(18, 8)
    )
{%- endmacro %}
