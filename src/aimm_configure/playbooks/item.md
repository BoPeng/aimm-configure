# Items: what to watch for

An `[item.<name>]` section makes aimm search for something and rate what it finds. Name a new
item after the thing, in one short lowercase word or two (`iphone`, `road_bike`).

- `search_phrases` (required): what the user would type in the marketplace's search box: a
  few short phrases for the same thing (brand and model, common names). Infer them.
- `max_price` / `min_price`: the price range, as a number (or a number and currency).
- `description`: what exactly the user wants, in plain words, for the AI that rates listings:
  model or generation, condition ("used is fine", "no cracks"), what to avoid. It is the most
  effective way to get good matches; write it from what the user said.
- `keywords` / `antikeywords`: hard filters for clear cases only, e.g.
  `antikeywords = ["case only", "for parts"]`; a listing they drop never reaches the AI.
- `rating`: how good a listing must be to notify (4 by default; 5 for great deals only).
- `extra_prompt`: other wishes about which listings are good, in the user's words.
- Location, schedule and notifications come from the marketplace and the user; set them on
  the item only if this item should differ.

The item is complete when it has `search_phrases` and the settings the user mentioned.
