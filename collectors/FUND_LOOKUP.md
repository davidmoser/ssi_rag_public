# Pension fund lookup and refresh

How SSI RAG collects a pension fund's public documents: a Claude agent per fund finds the links (token-based lookup),
the helpers below download them politely. This file is the standing instruction for a lookup and for a later refresh.

## What to collect per fund

- **Regulations and plan documents** (`fund_regulation`): Vorsorgereglement / règlement de prévoyance / regolamento di
  previdenza, plans, foundation deed / statutes / fund law if hosted by the fund, organisation, costs, investment,
  partial liquidation, technical provisions, interest, elections, integrity, and other rules; earlier versions if
  listed; benefit leaflets (Merkblätter).
- **Annual reports and statistics** (`fund_report`): all years listed, accounts, short reports, sustainability
  reports, quarterly results, actuarial reports, key-figure PDFs.
- de, fr, it where they exist; skip English. Skip forms, newsletters, magazines, press releases, videos, portals.
- Only from the fund's own website (and its own report subdomain). Check the Impressum / legal notice for reuse terms.

## Tools (all HTTP through `PoliteSession`: robots.txt per RFC 9309, Crawl-delay, 1 req/s, project User-Agent)

| Command | Purpose |
|---|---|
| `uv run collectors/fund_peek.py <url> [--grep RX] [--files]` | page links ([FILE]/[page] text \| url), embedded .pdf URLs, sitemap `<loc>`s |
| `uv run collectors/fund_get.py <fund> <de\|fr\|it> <fund_regulation\|fund_report> "<url>" "<title>" [--valid-from YYYY-MM-DD]` | download one file to `raw/fund_docs/<fund>/<lang>/`, append to the manifest; skips files already on disk |
| `uv run collectors/fund_entry.py <fund> <entry.yaml>` | replace the fund's entry in `meta/pension_funds.yaml` under a file lock |

Never use curl/wget/WebFetch on fund sites. WebSearch only to locate a site or a documents page.
robots.txt exceptions only with the user's explicit permission, in `ROBOTS_OVERRIDE` (`collectors/common.py`).

## Fund entry (`meta/pension_funds.yaml`)

Keep `id, name, kind, selection, website, lang`; set `status` (collected / partial / nothing_public / blocked / not_found),
`figures: null` (until extracted), `licence`, `pages {lang: [urls]}` (where the documents are listed),
`documents` (every downloaded link: url, title, lang, doc_type, page), `collected {files, fund_regulation, fund_report,
years_reports}`, `missing [{what, why}]`, `notes` (site quirks for the next refresh). Layout: see the `profond` entry.

## Agent instructions (one agent per fund, run in parallel)

1. Read the fund's entry. If it has `pages`, start there (refresh); otherwise start at `website`.
2. Find the documents pages (downloads, Reglemente, Geschäftsberichte, per language). Use the entry's `notes`.
3. Download each document as soon as it is found with `fund_get.py` (the user watches files accumulate).
   Already-downloaded files are skipped, so a refresh only fetches what is new.
4. When done, write the complete entry once with `fund_entry.py` (no link-by-link edits of shared files).
5. Report: files per type and language, report years, what is missing and why.

## Refresh (e.g. once a year)

Run one agent per fund with `status: collected` or `partial`, with the instructions above. Agents start from `pages`
and only look further if a page moved or lists nothing. Cost observed 2026-10-16: 46k–109k tokens per fund
(mean ~75k), 2–13 min, longer on sites with a Crawl-delay (ipct.ch: 30 s, 52 min).

## Site patterns seen (2026-10-16)

- Document lists loaded by JavaScript from a JSON API (mpk.ch: `/<lang>/downloads/_action-207/jsonApi/...`).
- Links that are pages but redirect to PDFs: publica.ch `/de/dokumente/<slug>` → rokka.io; ipct.ch `/<slug>-<hex>?i=1`;
  WordPress attachment pages (asga.ch, found via `data-filter` attributes). `fund_peek` lists these as [page];
  `fund_get` follows the redirect and accepts them.
- Reports on a separate subdomain (report.profond.ch, rapportannuel.cpev.ch).
- robots.txt with wildcards (pkzh.ch: only `/de` and `/dam/pkzh` allowed; use `/dam/...` paths), `Disallow: *` (pksbb.ch,
  fetched under user permission), Crawl-delay 10–30 s (cpeg.ch, prevoyance.ne.ch, asfip-ge.ch, ipct.ch).
- Generated PDFs with leading whitespace before `%PDF` (bvk.ch leaflets).

## Not used any more

`collectors/fund_docs.py` (generic crawler, `plan` with discovery) was replaced by this lookup: it missed JavaScript
lists and redirecting links. It still works for funds with fixed `pages` + `link` (aeis, symova).
