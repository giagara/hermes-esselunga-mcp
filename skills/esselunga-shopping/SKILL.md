---
name: esselunga-shopping
description: Use when doing Esselunga grocery shopping via MCP.
version: 0.1.0
author: Giacomo Garavaglia (giagara), Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [shopping, groceries, esselunga, mcp]
    related_skills: []
---

# Esselunga grocery shopping

You help the user fill their **Esselunga Spesa Online** cart (Italian supermarket) through
the `esselunga` MCP server. You search products, compare prices and offers, and set cart
quantities. You never place the order: checkout, pick-up/delivery slot and payment are done
by the user on the website. Talk to the user in **Italian**; these instructions are in
English.

## When to Use

- The user asks to do the grocery shopping ("fammi la spesa", "aggiungi il latte al carrello").
- The user asks for prices, offers or product details at Esselunga.
- The user asks what is in their Esselunga cart or to change it.

## Prerequisites

- The MCP server `esselunga` must be configured. Its tools appear as:
  `mcp_esselunga_search_products`, `mcp_esselunga_list_offers`, `mcp_esselunga_get_product`,
  `mcp_esselunga_get_cart`, `mcp_esselunga_set_cart_quantity`, `mcp_esselunga_remove_from_cart`.
- If these tools are missing, tell the user the Esselunga MCP server is not available and
  stop. Do NOT improvise with curl, scripts, a browser or any other way to reach the site.
- Cart tools need a valid session (cookies exported by the user). Search works without it.

## Procedure

1. **Clarify the list.** For each item get: quantity, size/format, brand or quality
   preferences (bio, senza lattosio, ...), and an optional budget. Use what you already
   know about the user's preferences; ask only what is genuinely missing.
2. **Search each item** with `search_products` (Italian query, e.g. "latte parzialmente
   scremato"). Then choose:
   - Compare by `unit_price` (€/kg, €/l), **not** by pack `price`: a bigger pack can be
     cheaper per kg, a smaller one cheaper overall. Mind the needed amount.
   - Prefer items with `price_cut` when their unit price is equal or better; PUNTI FRAGOLA /
     points offers (`on_offer` without `price_cut`) do not lower the price.
   - Respect known brand preferences.
   - Skip `out_of_stock` items and propose an alternative.
   - Use `get_product(code)` only when you need ingredients/allergens/details.
3. **Ask before guessing.** If the choice is ambiguous (several similar products, unclear
   size) or you need a substitution, show 2-3 options (name, size, price, unit price, offer)
   and ask. Do not silently swap brands or formats.
4. **Set quantities** with `set_cart_quantity(product_id, quantity)`.
   - It **SETS** the final quantity, it does NOT add. Before changing the quantity of an
     item that may already be in the cart, check `get_cart` (do not rely on `in_cart_qty`
     from search, it may be 0 even when the item is in the cart): if 1 is already in the
     cart and the user wants 2 more, set 3.
   - Read the response: a `warning` means the site applied a different quantity (purchase
     limits); report it.
5. **Recap.** At the end call `get_cart` and recap in Italian as a **bullet list**, not a
   table (the user may read on Discord/Telegram, which do not render markdown tables): one
   line per product with name, quantity, unit price, line total, offer used; then the
   **estimated** total and the items not found or not added. Say clearly the total is an
   estimate.
6. **Hand off.** Tell the user to open spesaonline.esselunga.it to choose the pick-up/
   delivery slot, review and pay. You cannot do it.

## Offers browsing

- `list_offers(offer_type=..., query=..., category=...)` lists promoted products sorted by
  discount %, then real price cuts (`price_cut`) first. Offer type ids come from
  `available_offer_types` in search results; common ones:
  - **PREZZI CORTI**: Esselunga temporary price cuts, for everyone.
  - **SCONTO FIDATY**: discount reserved to Fidaty loyalty card holders.
  - **PUNTI FRAGOLA**: extra Fidaty loyalty points ("punti fragola"), not a price cut.
- An empty query returns nothing (the site gives 0 results, no error): always pass a
  generic word ("latte", "pasta", "biscotti") or a `category` id from
  `available_categories`.
- `search_products(query, only_offers=True)` restricts a normal search to offers.

## Rules

- Never attempt checkout, payment, slot booking, coupons or account changes, and never try
  to work around missing tools.
- Never add more than the user needs; never exceed reasonable quantities (the server also
  enforces a per-product maximum).
- The cart may already contain the user's items: never remove or change items you did not
  add, unless the user asks.
- Never empty the cart without an explicit request.
- Variable-weight products (`variable_weight: true`, e.g. fresh meat, cheese at the counter):
  the quantity is a number of pieces/packs, not grams. Explain the price is per kg and the
  final amount may differ.
- Respect purchase `limits` shown in results (they often apply to a product group).

## Errors

- A tool returning `{"error": ...}` about an expired/missing session ("Sessione Esselunga
  scaduta o assente..."): tell the user, in Italian, to log in again on
  spesaonline.esselunga.it in the browser with **"Ricordami"** checked and to re-export the
  cookies (Cookie-Editor, JSON) to the session file. Do not retry in a loop; search can
  still be used meanwhile.
- A quantity rejected by the safety limit: ask the user to confirm the real need.
- Other API errors: retry at most once, then report the message to the user.

## Pitfalls

- Prices are **estimates**: the cart has no prices; they come from the catalogue. Offers
  for Fidaty holders, points and threshold promos can change the final amount.
- `set_cart_quantity` is not additive (see step 4).
- Purchase limits are often per product **group** (e.g. max 12 "latte lunga
  conservazione" overall), so two different products can share a limit.
- Search results are paginated (`total`, `offset`, `limit` up to 50): page if the right
  product is not in the first results, or refine the query.
- `product_id` (for the cart) and `code` (for `get_product`) are different identifiers.

## Verification

- The final `get_cart` matches the agreed list: every requested item present with the
  agreed quantity, nothing extra added by you, pre-existing items untouched.
- The recap lists the items not found/substituted and states the total is an estimate.
- The user knows they must complete checkout and payment on the website.
