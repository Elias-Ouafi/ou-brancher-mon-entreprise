-- Projection locale en km : suffit aux courtes distances, le seul usage qui compte ici
{% macro distance_km(lat1, lon1, lat2, lon2) -%}
    sqrt(
        pow(({{ lat2 }} - {{ lat1 }}) * 111.32, 2)
        + pow(({{ lon2 }} - {{ lon1 }}) * 111.32 * cos(radians({{ lat1 }})), 2)
    )
{%- endmacro %}

-- Au plus près du segment, pas de ses extrémités : une section fait parfois des dizaines de km
{% macro distance_segment_km(lat, lon, lat1, lon1, lat2, lon2) -%}
    {%- set kx = "(111.32 * cos(radians(" ~ lat ~ ")))" -%}
    {%- set ax = "((" ~ lon1 ~ " - " ~ lon ~ ") * " ~ kx ~ ")" -%}
    {%- set ay = "((" ~ lat1 ~ " - " ~ lat ~ ") * 111.32)" -%}
    {%- set dx = "((" ~ lon2 ~ " - " ~ lon1 ~ ") * " ~ kx ~ ")" -%}
    {%- set dy = "((" ~ lat2 ~ " - " ~ lat1 ~ ") * 111.32)" -%}
    {%- set t = "coalesce(greatest(0, least(1, -(" ~ ax ~ " * " ~ dx ~ " + " ~ ay ~ " * " ~ dy
        ~ ") / nullif(" ~ dx ~ " * " ~ dx ~ " + " ~ dy ~ " * " ~ dy ~ ", 0))), 0)" -%}
    sqrt(pow({{ ax }} + {{ t }} * {{ dx }}, 2) + pow({{ ay }} + {{ t }} * {{ dy }}, 2))
{%- endmacro %}
