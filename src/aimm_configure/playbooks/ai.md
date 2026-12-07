# AI services: who rates listings

An `[ai.<name>]` section is an AI service (its plugin is its `provider`, by default the one its
name names). Use the starter section of its provider for a new one. `model` picks the model (a
provider may name tiers instead); `api_key` is only a reference to an environment variable,
and most providers read their key from one by default. Items use every enabled AI section
unless they name some (`ai`). Changes take effect the next time aimm starts.
