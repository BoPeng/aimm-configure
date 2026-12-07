# Regions: places searched together

A `[region.<name>]` section lists places (`search_city`, each a value or a table of values by
marketplace type) with a `radius` and `city_name` for each. A marketplace or an item uses it
with `search_region`. Never guess a location value: use `find_location`.
