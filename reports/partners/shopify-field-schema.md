# Observed Shopify response fields

Source: the successful 19-call run begun 2026-12-09T00:39:13.397490Z (December 8, 18:39:13 Chicago).
This table covers all 172 distinct normalized paths across 18 catalog responses. The tools/list
response is excluded. These responses contain 146 product and 150 variant appearances, with
repeated products across probes. They are not unique-product counts.

Normalization: get_product uses `$.product`; here it shares `$.products[]` with search/lookup.
Presence counts include repeated appearances. Parent totals include responses in which a child
was absent. For array items, the parent denominator counts arrays, so the ratio may exceed 1.
The normalized product-item row also counts the three singleton detail-response parents.
Capability-name keys contain literal dots and are shown as returned by the profiler; their
denominators use the recorded parent count. A field observed in all parents is not guaranteed
by the API. Types are Python JSON-decoding types. No field values, prices or merchant records
are retained here.

Shopify documents these product fields as inferred: description, options, metadata.top_features,
metadata.unique_selling_points; variants[].condition is also inferred. Nested option labels
inherit that caveat. Field presence does not verify any merchant claim.

| Normalized path | Observed types | Present / parents | Nulls | Responses containing path / 18 |
| --- | --- | --- | --- | --- |
| `$` | dict: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.messages` | list: 15 | 15 / 18 | 0 | 15 / 18 |
| `$.messages[]` | dict: 1 | 1 / 15 | 0 | 1 / 18 |
| `$.messages[].code` | str: 1 | 1 / 1 | 0 | 1 / 18 |
| `$.messages[].content` | str: 1 | 1 / 1 | 0 | 1 / 18 |
| `$.messages[].data` | dict: 1 | 1 / 1 | 0 | 1 / 18 |
| `$.messages[].data.applied_usd` | dict: 1 | 1 / 1 | 0 | 1 / 18 |
| `$.messages[].data.applied_usd.max` | float: 1 | 1 / 1 | 0 | 1 / 18 |
| `$.messages[].data.applied_usd.min` | float: 1 | 1 / 1 | 0 | 1 / 18 |
| `$.messages[].data.conversion` | dict: 1 | 1 / 1 | 0 | 1 / 18 |
| `$.messages[].data.conversion.max` | str: 1 | 1 / 1 | 0 | 1 / 18 |
| `$.messages[].data.conversion.min` | str: 1 | 1 / 1 | 0 | 1 / 18 |
| `$.messages[].data.request_currency` | str: 1 | 1 / 1 | 0 | 1 / 18 |
| `$.messages[].path` | str: 1 | 1 / 1 | 0 | 1 / 18 |
| `$.messages[].type` | str: 1 | 1 / 1 | 0 | 1 / 18 |
| `$.pagination` | dict: 14 | 14 / 18 | 0 | 14 / 18 |
| `$.pagination.cursor` | str: 14 | 14 / 14 | 0 | 14 / 18 |
| `$.pagination.has_next_page` | bool: 14 | 14 / 14 | 0 | 14 / 18 |
| `$.pagination.total_count` | int: 14 | 14 / 14 | 0 | 14 / 18 |
| `$.products` | list: 15 | 15 / 18 | 0 | 15 / 18 |
| `$.products[]` | dict: 146 | 146 / 18 | 0 | 18 / 18 |
| `$.products[].description` | dict: 146 | 146 / 146 | 0 | 18 / 18 |
| `$.products[].description.plain` | str: 146 | 146 / 146 | 0 | 18 / 18 |
| `$.products[].handle` | str: 146 | 146 / 146 | 0 | 18 / 18 |
| `$.products[].id` | str: 146 | 146 / 146 | 0 | 18 / 18 |
| `$.products[].media` | list: 146 | 146 / 146 | 0 | 18 / 18 |
| `$.products[].media[]` | dict: 176 | 176 / 146 | 0 | 18 / 18 |
| `$.products[].media[].alt_text` | str: 176 | 176 / 176 | 0 | 18 / 18 |
| `$.products[].media[].duration` | int: 2 | 2 / 176 | 0 | 1 / 18 |
| `$.products[].media[].height` | int: 163 | 163 / 176 | 0 | 18 / 18 |
| `$.products[].media[].preview` | dict: 176 | 176 / 176 | 0 | 18 / 18 |
| `$.products[].media[].preview.height` | int: 176 | 176 / 176 | 0 | 18 / 18 |
| `$.products[].media[].preview.url` | str: 176 | 176 / 176 | 0 | 18 / 18 |
| `$.products[].media[].preview.width` | int: 176 | 176 / 176 | 0 | 18 / 18 |
| `$.products[].media[].sources` | list: 12 | 12 / 176 | 0 | 1 / 18 |
| `$.products[].media[].sources[]` | dict: 28 | 28 / 12 | 0 | 1 / 18 |
| `$.products[].media[].sources[].filesize` | int: 20 | 20 / 28 | 0 | 1 / 18 |
| `$.products[].media[].sources[].format` | str: 28 | 28 / 28 | 0 | 1 / 18 |
| `$.products[].media[].sources[].height` | int: 8 | 8 / 28 | 0 | 1 / 18 |
| `$.products[].media[].sources[].mime_type` | str: 28 | 28 / 28 | 0 | 1 / 18 |
| `$.products[].media[].sources[].url` | str: 28 | 28 / 28 | 0 | 1 / 18 |
| `$.products[].media[].sources[].width` | int: 8 | 8 / 28 | 0 | 1 / 18 |
| `$.products[].media[].type` | str: 176 | 176 / 176 | 0 | 18 / 18 |
| `$.products[].media[].url` | str: 176 | 176 / 176 | 0 | 18 / 18 |
| `$.products[].media[].width` | int: 163 | 163 / 176 | 0 | 18 / 18 |
| `$.products[].metadata` | dict: 139 | 139 / 146 | 0 | 17 / 18 |
| `$.products[].metadata.top_features` | list: 135 | 135 / 139 | 0 | 17 / 18 |
| `$.products[].metadata.top_features[]` | str: 660 | 660 / 135 | 0 | 17 / 18 |
| `$.products[].metadata.unique_selling_points` | list: 139 | 139 / 139 | 0 | 17 / 18 |
| `$.products[].metadata.unique_selling_points[]` | str: 139 | 139 / 139 | 0 | 17 / 18 |
| `$.products[].options` | list: 69 | 69 / 146 | 0 | 14 / 18 |
| `$.products[].options[]` | dict: 98 | 98 / 69 | 0 | 14 / 18 |
| `$.products[].options[].name` | str: 98 | 98 / 98 | 0 | 14 / 18 |
| `$.products[].options[].values` | list: 98 | 98 / 98 | 0 | 14 / 18 |
| `$.products[].options[].values[]` | dict: 1156 | 1156 / 98 | 0 | 14 / 18 |
| `$.products[].options[].values[].available` | bool: 1 | 1 / 1156 | 0 | 1 / 18 |
| `$.products[].options[].values[].exists` | bool: 1 | 1 / 1156 | 0 | 1 / 18 |
| `$.products[].options[].values[].label` | str: 1156 | 1156 / 1156 | 0 | 14 / 18 |
| `$.products[].price_range` | dict: 146 | 146 / 146 | 0 | 18 / 18 |
| `$.products[].price_range.max` | dict: 146 | 146 / 146 | 0 | 18 / 18 |
| `$.products[].price_range.max.amount` | int: 146 | 146 / 146 | 0 | 18 / 18 |
| `$.products[].price_range.max.currency` | str: 146 | 146 / 146 | 0 | 18 / 18 |
| `$.products[].price_range.min` | dict: 146 | 146 / 146 | 0 | 18 / 18 |
| `$.products[].price_range.min.amount` | int: 146 | 146 / 146 | 0 | 18 / 18 |
| `$.products[].price_range.min.currency` | str: 146 | 146 / 146 | 0 | 18 / 18 |
| `$.products[].rating` | dict: 76 | 76 / 146 | 0 | 16 / 18 |
| `$.products[].rating.count` | int: 76 | 76 / 76 | 0 | 16 / 18 |
| `$.products[].rating.scale_max` | int: 76 | 76 / 76 | 0 | 16 / 18 |
| `$.products[].rating.scale_min` | int: 76 | 76 / 76 | 0 | 16 / 18 |
| `$.products[].rating.value` | float: 76 | 76 / 76 | 0 | 16 / 18 |
| `$.products[].selected` | list: 3 | 3 / 146 | 0 | 3 / 18 |
| `$.products[].title` | str: 146 | 146 / 146 | 0 | 18 / 18 |
| `$.products[].variants` | list: 146 | 146 / 146 | 0 | 18 / 18 |
| `$.products[].variants[]` | dict: 150 | 150 / 146 | 0 | 18 / 18 |
| `$.products[].variants[].availability` | dict: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].availability.available` | bool: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].availability.running_low` | bool: 7 | 7 / 150 | 0 | 3 / 18 |
| `$.products[].variants[].checkout_url` | str: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].condition` | list: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].condition[]` | str: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].description` | dict: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].description.plain` | str: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].eligible` | dict: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].eligible.native_checkout` | bool: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].fulfillment` | dict: 111 | 111 / 150 | 0 | 17 / 18 |
| `$.products[].variants[].fulfillment.methods` | list: 111 | 111 / 111 | 0 | 17 / 18 |
| `$.products[].variants[].fulfillment.methods[]` | dict: 111 | 111 / 111 | 0 | 17 / 18 |
| `$.products[].variants[].fulfillment.methods[].availability` | dict: 111 | 111 / 111 | 0 | 17 / 18 |
| `$.products[].variants[].fulfillment.methods[].availability.available` | bool: 111 | 111 / 111 | 0 | 17 / 18 |
| `$.products[].variants[].fulfillment.methods[].options` | list: 111 | 111 / 111 | 0 | 17 / 18 |
| `$.products[].variants[].fulfillment.methods[].options[]` | dict: 111 | 111 / 111 | 0 | 17 / 18 |
| `$.products[].variants[].fulfillment.methods[].options[].free_threshold` | dict: 48 | 48 / 111 | 0 | 15 / 18 |
| `$.products[].variants[].fulfillment.methods[].options[].free_threshold.amount` | int: 48 | 48 / 48 | 0 | 15 / 18 |
| `$.products[].variants[].fulfillment.methods[].options[].free_threshold.currency` | str: 48 | 48 / 48 | 0 | 15 / 18 |
| `$.products[].variants[].fulfillment.methods[].options[].id` | str: 111 | 111 / 111 | 0 | 17 / 18 |
| `$.products[].variants[].fulfillment.methods[].options[].title` | str: 111 | 111 / 111 | 0 | 17 / 18 |
| `$.products[].variants[].fulfillment.methods[].options[].total` | dict: 111 | 111 / 111 | 0 | 17 / 18 |
| `$.products[].variants[].fulfillment.methods[].options[].total.amount` | int: 111 | 111 / 111 | 0 | 17 / 18 |
| `$.products[].variants[].fulfillment.methods[].options[].total.currency` | str: 111 | 111 / 111 | 0 | 17 / 18 |
| `$.products[].variants[].fulfillment.methods[].type` | str: 111 | 111 / 111 | 0 | 17 / 18 |
| `$.products[].variants[].handle` | str: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].id` | str: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].inputs` | list: 3 | 3 / 150 | 0 | 1 / 18 |
| `$.products[].variants[].inputs[]` | dict: 3 | 3 / 3 | 0 | 1 / 18 |
| `$.products[].variants[].inputs[].id` | str: 3 | 3 / 3 | 0 | 1 / 18 |
| `$.products[].variants[].inputs[].match` | str: 3 | 3 / 3 | 0 | 1 / 18 |
| `$.products[].variants[].list_price` | dict: 63 | 63 / 150 | 0 | 16 / 18 |
| `$.products[].variants[].list_price.amount` | int: 63 | 63 / 63 | 0 | 16 / 18 |
| `$.products[].variants[].list_price.currency` | str: 63 | 63 / 63 | 0 | 16 / 18 |
| `$.products[].variants[].media` | list: 149 | 149 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].media[]` | dict: 149 | 149 / 149 | 0 | 18 / 18 |
| `$.products[].variants[].media[].alt_text` | str: 149 | 149 / 149 | 0 | 18 / 18 |
| `$.products[].variants[].media[].height` | int: 149 | 149 / 149 | 0 | 18 / 18 |
| `$.products[].variants[].media[].preview` | dict: 149 | 149 / 149 | 0 | 18 / 18 |
| `$.products[].variants[].media[].preview.height` | int: 149 | 149 / 149 | 0 | 18 / 18 |
| `$.products[].variants[].media[].preview.url` | str: 149 | 149 / 149 | 0 | 18 / 18 |
| `$.products[].variants[].media[].preview.width` | int: 149 | 149 / 149 | 0 | 18 / 18 |
| `$.products[].variants[].media[].type` | str: 149 | 149 / 149 | 0 | 18 / 18 |
| `$.products[].variants[].media[].url` | str: 149 | 149 / 149 | 0 | 18 / 18 |
| `$.products[].variants[].media[].width` | int: 149 | 149 / 149 | 0 | 18 / 18 |
| `$.products[].variants[].options` | list: 67 | 67 / 150 | 0 | 14 / 18 |
| `$.products[].variants[].options[]` | dict: 96 | 96 / 67 | 0 | 14 / 18 |
| `$.products[].variants[].options[].label` | str: 96 | 96 / 96 | 0 | 14 / 18 |
| `$.products[].variants[].options[].name` | str: 96 | 96 / 96 | 0 | 14 / 18 |
| `$.products[].variants[].price` | dict: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].price.amount` | int: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].price.currency` | str: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].rating` | dict: 72 | 72 / 150 | 0 | 15 / 18 |
| `$.products[].variants[].rating.count` | int: 72 | 72 / 72 | 0 | 15 / 18 |
| `$.products[].variants[].rating.scale_max` | int: 72 | 72 / 72 | 0 | 15 / 18 |
| `$.products[].variants[].rating.scale_min` | int: 72 | 72 / 72 | 0 | 15 / 18 |
| `$.products[].variants[].rating.value` | float: 72 | 72 / 72 | 0 | 15 / 18 |
| `$.products[].variants[].requires` | dict: 7 | 7 / 150 | 0 | 3 / 18 |
| `$.products[].variants[].requires.selling_plan` | bool: 7 | 7 / 7 | 0 | 3 / 18 |
| `$.products[].variants[].requires.shipping` | bool: 7 | 7 / 7 | 0 | 3 / 18 |
| `$.products[].variants[].seller` | dict: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].seller.domain` | str: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].seller.id` | str: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].seller.links` | list: 149 | 149 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].seller.links[]` | dict: 563 | 563 / 149 | 0 | 18 / 18 |
| `$.products[].variants[].seller.links[].type` | str: 563 | 563 / 563 | 0 | 18 / 18 |
| `$.products[].variants[].seller.links[].url` | str: 563 | 563 / 563 | 0 | 18 / 18 |
| `$.products[].variants[].seller.name` | str: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].seller.url` | str: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].seller_product_id` | str: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].source` | str: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].title` | str: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.products[].variants[].url` | str: 150 | 150 / 150 | 0 | 18 / 18 |
| `$.ucp` | dict: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities` | dict: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.shopify.catalog.global` | list: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.shopify.catalog.global[]` | dict: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.shopify.catalog.global[].extends` | list: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.shopify.catalog.global[].extends[]` | str: 36 | 36 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.shopify.catalog.global[].requires` | dict: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.shopify.catalog.global[].requires.protocol` | dict: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.shopify.catalog.global[].requires.protocol.min` | str: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.shopify.catalog.global[].schema` | str: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.shopify.catalog.global[].spec` | str: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.shopify.catalog.global[].version` | str: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.ucp.shopping.catalog.lookup` | list: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.ucp.shopping.catalog.lookup[]` | dict: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.ucp.shopping.catalog.lookup[].schema` | str: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.ucp.shopping.catalog.lookup[].spec` | str: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.ucp.shopping.catalog.lookup[].version` | str: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.ucp.shopping.catalog.search` | list: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.ucp.shopping.catalog.search[]` | dict: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.ucp.shopping.catalog.search[].schema` | str: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.ucp.shopping.catalog.search[].spec` | str: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.capabilities.dev.ucp.shopping.catalog.search[].version` | str: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.status` | str: 18 | 18 / 18 | 0 | 18 / 18 |
| `$.ucp.version` | str: 18 | 18 / 18 | 0 | 18 / 18 |
