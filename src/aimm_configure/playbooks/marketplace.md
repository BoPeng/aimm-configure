# Marketplaces: where to search

A `[marketplace.<name>]` section is a marketplace to search (its plugin is its `market_type`,
by default the one its name names, e.g. `[marketplace.ebay]`), with defaults for every item:
location (`search_city`, `radius`), price, condition, how often to search.

- Use the starter section of its provider as the template for a new one.
- Keys of the marketplace (app ids, passwords) are only references to environment variables.
- `search_city` comes from `find_location` or from the user; never guess it.
- Changing a marketplace changes every item that searches it: say so.
