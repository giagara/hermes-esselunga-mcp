# hermes-esselunga-mcp

Server **MCP (stdio)** in Python che permette a un agente AI (pensato per un profilo
[Hermes Agent](https://github.com/NousResearch/hermes-agent) sullo stesso server) di:

- cercare prodotti, prezzi e prezzo al kg/litro su **Esselunga Spesa Online**;
- sfogliare le offerte (PREZZI CORTI, SCONTO FIDATY, PUNTI FRAGOLA, ...);
- leggere i dettagli di un prodotto (ingredienti, conservazione...);
- vedere e modificare il **carrello** (impostare quantità, rimuovere prodotti).

Il repository include anche la skill Hermes [`skills/esselunga-shopping`](skills/esselunga-shopping/SKILL.md)
che insegna all'agente come fare la spesa con questi strumenti.

> **Checkout, scelta della fascia oraria, pagamento, ordini, coupon e modifiche al profilo
> NON sono supportati, di proposito.** L'agente prepara il carrello; la conferma
> dell'ordine la fai tu sul sito.

Progetto non ufficiale, non affiliato a Esselunga S.p.A. Usa le API JSON interne del sito
(documentate in [`docs/api-notes.md`](docs/api-notes.md)), che possono cambiare senza
preavviso.

## Strumenti MCP

| Tool | Cosa fa |
|---|---|
| `search_products` | Ricerca prodotti (filtri: solo offerte, tipo offerta, categoria; paginazione, max 50) |
| `list_offers` | Prodotti in offerta, ordinati per sconto % |
| `get_product` | Dettaglio prodotto per `code` (testo pulito, troncato) |
| `get_cart` | Carrello con prezzi **stimati** e totale stimato |
| `set_cart_quantity` | **Imposta** (non somma) la quantità di un prodotto; 0 = rimuovi |
| `remove_from_cart` | Rimuove un prodotto dal carrello |

In Hermes gli strumenti compaiono come `mcp_esselunga_<tool>` (es. `mcp_esselunga_search_products`).

## Installazione

Requisiti: Python ≥ 3.11, Linux/macOS.

```bash
git clone https://github.com/giagara/hermes-esselunga-mcp.git
cd hermes-esselunga-mcp
python3 -m venv .venv
.venv/bin/pip install -e .            # oppure '.[dev]' per i test
```

Il comando del server è `.venv/bin/esselunga-mcp` (trasporto stdio).

## Sessione: esportare i cookie dal browser

Il login Esselunga è protetto da reCAPTCHA, quindi **il server non fa login e non vuole
username/password**. Usa i cookie di una sessione aperta da te nel browser:

1. Installa l'estensione **Cookie-Editor** (Chrome/Firefox).
2. Vai su <https://spesaonline.esselunga.it>, fai login spuntando **"Ricordami"**.
3. Sempre su `spesaonline.esselunga.it`, apri Cookie-Editor → **Export** → **JSON**
   (copia negli appunti).
4. Salva il contenuto in un file, es. `~/esselunga/session.json`, e proteggilo:
   `chmod 600 ~/esselunga/session.json`.
5. Indica il percorso con `ESSELUNGA_SESSION_FILE`.

Assicurati che l'export contenga i cookie persistenti `rmbme-sso-x`, `trusted_token`,
`gescliweb.sso.is-logged-user` (dominio `.esselunga.it`): servono al **rinnovo
silenzioso**. Quando la sessione web scade (401), il server la rinnova da solo con questi
cookie (senza captcha), riprova una volta e **riscrive il file di sessione** (scrittura
atomica, permessi 600). Se anche il rinnovo fallisce (es. "Ricordami" scaduto, circa ogni
3 mesi) gli strumenti del carrello restituiscono un errore in italiano: rifai login nel
browser con "Ricordami" e riesporta i cookie.

Senza file di sessione la ricerca e i dettagli funzionano comunque (anonimi); il carrello no.

## Configurazione

Variabili d'ambiente (vedi [`.env.example`](.env.example); viene letto anche un `.env`
nella directory corrente). **Non servono credenziali.**

| Variabile | Default | Descrizione |
|---|---|---|
| `ESSELUNGA_SESSION_FILE` | `./session.json` | Export JSON di Cookie-Editor |
| `ESSELUNGA_NAVIGATION` | `drive` | `drive` = Clicca e Vai (ritiro), `supermercato` = consegna a casa |
| `ESSELUNGA_MAX_QTY_PER_ITEM` | `20` | Quantità massima accettata per singolo prodotto |
| `ESSELUNGA_MIN_INTERVAL` | `0.5` | Secondi minimi tra due richieste HTTP |

### Hermes

In `config.yaml` del profilo Hermes:

```yaml
mcp_servers:
  esselunga:
    command: "/ABSOLUTE/PATH/hermes-esselunga-mcp/.venv/bin/esselunga-mcp"
    env:
      ESSELUNGA_SESSION_FILE: "/ABSOLUTE/PATH/session.json"
      ESSELUNGA_NAVIGATION: "drive"
    timeout: 120
```

Note:
- Hermes espone gli strumenti come `mcp_esselunga_<tool>`.
- L'ambiente del sottoprocesso MCP è filtrato: passa le impostazioni tramite `env`
  (con percorsi assoluti), non contare sulle variabili della shell.
- Per la skill, copia (o collega) `skills/esselunga-shopping/` nella directory skills del
  profilo Hermes.

## Sicurezza

- **Allow-list** nel codice: il client può chiamare solo `search/facet`,
  `displayable/detail/code/{code}`, `auth/trolley`, `auth/trolley/item` (POST) e
  `auth/trolley/item/{id}` (DELETE), più il GET di rinnovo sessione
  (`/commerce/login/spesaonline`, redirect seguiti solo su `*.esselunga.it`). Qualsiasi altro
  percorso (checkout, ordini, pagamento, profilo, logout, coupon...) viene rifiutato prima
  di qualsiasi richiesta di rete; è coperto da test.
- Nessun valore di cookie o token XSRF viene loggato o restituito; i messaggi di errore
  sono ripuliti (redaction).
- Limite di quantità per prodotto, throttling (≥ 0,5 s tra richieste), timeout 30 s,
  nessun retry automatico (tranne l'unico retry dopo il rinnovo sessione).
- Il file di sessione equivale a un accesso al tuo account: tienilo `chmod 600`, fuori dal
  repository (è in `.gitignore`) e non condividerlo.

## Limiti e avvertenze

- I prezzi del carrello sono **stime**: l'API del carrello non li espone, vengono presi dal
  catalogo (prodotti a peso variabile, promozioni a soglia, punti e coupon personali possono
  cambiare il totale reale). Il totale definitivo è quello mostrato dal sito al checkout.
- `list_offers` senza `query`: non è verificato che il sito accetti una ricerca vuota; se
  fallisce, usare una parola generica (es. "latte") o una categoria.
- `only_offers` filtra con tutti i tipi di offerta presenti nei facet della ricerca; si
  presume che più id nello stesso filtro siano in OR (come nel sito).
- **Termini d'uso**: le API usate sono interne e non documentate. Usa il progetto per uso
  personale, con moderazione (il throttling è attivo di default), a tuo rischio. Esselunga
  può cambiare il sito o limitare l'accesso in qualsiasi momento.

## Sviluppo

```bash
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest -q            # test offline (HTTP mockato con respx)
.venv/bin/ruff check .
.venv/bin/python scripts/smoke_stdio.py   # avvia il server stdio: initialize + tools/list
```

I test non fanno mai chiamate di rete reali; le fixture in `tests/fixtures/` sono risposte
reali registrate.

## Licenza

MIT
