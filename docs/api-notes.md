# Esselunga Spesa Online - spike findings (throwaway)

Date: 2026-12-22. Probes made with curl + reading the Angular bundle `/ng-app/shell.min.js`.

## Works without login (verified, plain HTTP, no browser)
- Session: GET https://spesaonline.esselunga.it/commerce/nav/supermercato -> cookies JSESSIONID + BIGipServer (F5). No WAF/bot wall seen.
- Every non-`auth/` call needs header `X-PAGE-PATH: supermercato` (otherwise ECOM-999 "Senza sessione e' obbligatorio l'HeadParam X-PAGE-PATH").
- Search: POST /commerce/resources/search/facet
  body `{"query":"latte","start":0,"length":50,"filters":[]}`
  -> displayables.entities[] with code, description, brand, price, discountedPrice, label (unit price),
     outOfStock, promotionsDetail[{description,promoType,fidaVepr}], values[] (LIMITS = purchase limits), vat, imageURL;
     displayables.rowCount for paging; filterManagers = facets (category, brand, sub_brand, tag, promozioni).
- Offers filter: `"filters":[{"type":"MSF_PROMO","ids":["PREZZI CORTI"]}]`. Promo ids seen: PREZZI CORTI, SCONTO FIDATY, PUNTI FRAGOLA.
- Other: POST search/suggest/query, search/suggest/category, search/menu (category browse), search/promoted;
  GET displayable/detail/code/{code}; POST displayable/productset; GET config/v1/env.

## Needs login (endpoints from the bundle, NOT yet tested)
- Calls under /commerce/resources/auth/ need header `X-XSRF-TOKEN` = value of cookie `XSRF-ECOM-TOKEN`.
- Cart: GET auth/trolley; POST auth/trolley/item {productId, quantity, productIntervalId, productAttributeIds, productOrigin, forced};
  DELETE auth/trolley/item/{trolleyItemId}; POST auth/massiveAddToTrolley/add {productId: qty}; POST auth/trolley/delete_items.
- Personal promos: GET auth/promotions, auth/promotions/coupon, auth/promotion/mui/v1/custom.
- Checkout endpoints exist (auth/checkout/*): must never be called by the tool.

## Login: the blocker
- /commerce/login/spesaonline -> account.esselunga.it/area-utenti/applicationCheck, form POST /area-utenti/loginExt
  (username, password, daru, appName=spesaOnLine, rememberme) protected by a Google reCAPTCHA v2 checkbox.
- Do not automate around the captcha. Viable path: human logs in once (with "ricordami"), tool reuses the session cookies;
  check whether the remember-me / `loginFormRefresh` (refresh=true) flow renews the session without captcha.

## Environment note
Headless Chromium cannot start in the agent container (missing libglib/libnss/X libs, no root).

## Logged-in tests (2026-12-22, with user-exported session.json) - VERIFIED
- GET auth/trolley (header X-XSRF-TOKEN = cookie XSRF-ECOM-TOKEN) -> {trolleyId, storeId, trolleyItems[], totalQuantity}.
- POST auth/trolley/item {productId, quantity, productIntervalId:null, productAttributeIds:[], productOrigin:null, forced:false}
  -> {trolleyItemId, feedbackMessages}. Same call with a new quantity SETS the quantity (not additive).
- DELETE auth/trolley/item/{trolleyItemId} -> 200. Cart restored to empty after test (1 item, 0.30 EUR, Smart sale).
- trolleyItems have no price fields (price None): prices must be joined from search/detail.
- Silent renewal: with ONLY persistent cookies (rmbme-sso-x "remember me", trusted_token, gescliweb.sso.is-logged-user),
  GET /commerce/login/spesaonline -> account.esselunga.it applicationCheck -> back with esseiaOtp -> new JSESSIONID + XSRF.
  No captcha. Authenticated trolley call works afterwards. rmbme-sso-x expires ~March 2027.
- Post-login landing was /commerce/nav/drive (account default navigation?) - check store/navigation before pricing.
