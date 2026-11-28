# Collecting sources

Read this before collecting or adding a source. Access details, scope decisions and gaps per source are in the source
entries in `meta/`.

## Collectors

- One script per source in `collectors/`, each idempotent and resumable (skip files whose sha256 is already recorded in
  the manifest).
- Collector scripts do their HTTP through `PoliteSession` in `common.py`: at most 1 request/second per host, robots.txt
  respected, a User-Agent with a contact address. This is for scripts that download automatically, not for looking
  something up on the web during a session.
- Languages: collect German, French and Italian versions wherever they exist. Court decisions come only in their original
  language.
- Stop and report to me before any download larger than 5 GB or any source whose terms are unclear.
- Each collector logs to `logs/<source>.log`.
- Check integrity with `uv run collectors/check_manifest.py` (missing files, sha256, missing text).

## Source entries

- Where each source stands: its `status`, `done`, `next` and `blocked_on` fields in `meta/legal_sources.yaml`,
  `meta/benchmark_sources.yaml` and `meta/pension_funds.yaml`.
- Every source entry in `meta/legal_sources.yaml` and `meta/benchmark_sources.yaml` (and `meta/pension_funds.yaml` as a
  whole) has, right below `status:`, four short free-text fields: `updated` (date), `done` (what we did with the source
  and whether we have all of it), `next` (next planned step) and `blocked_on` (the open question we are waiting on, or
  null). Update them whenever work on a source ends or a decision about it changes. Gaps go under `missing:`
  (what was not collected and why).
- `meta/pension_funds.yaml` lists every fund worked on, with basic figures from its own latest annual report.

## Parallel agents

Show work live where nothing can conflict, batch it where parallel writers would:
- Downloaded files (`raw/`): written one by one as found, so they visibly accumulate.
- `meta/manifest.jsonl`: appended per file (single-line appends are safe in parallel).
- Logs: per agent or per source, written continuously.
- Shared YAML/Markdown (`meta/pension_funds.yaml`, `meta/legal_sources.yaml`): each agent writes its part once, when it is
  done, through a locked update (`collectors/fund_entry.py` for fund entries). No link-by-link edits, since concurrent
  read-modify-write would lose changes.

## Rules per source

- Fedlex: `fedlex.data.admin.ch/robots.txt` disallows `/filestore/*`; fetch the same path from `www.fedlex.admin.ch`.
  Older BBl scans at `www.amtsdruckschriften.bar.admin.ch` are robots-blocked; do not fetch them. Act list:
  `meta/fedlex_acts.yaml`; partial acts (ZGB, OR, DBG, StHG, EFTA) are collected whole, only the named articles
  are in scope. New acts: add their abbreviations via `collectors/citations.py`.
- `backend.bsv.admin.ch/robots.txt` disallows everything: no files from www.bsv.admin.ch pages.
- BSV, OAK, leaflets, FAQ and fund documents are stored internal-only (`licence_note`). AHV/IV leaflets and Symova
  documents: never republish.
- Pension funds: follow `collectors/FUND_LOOKUP.md`. Only from the fund's own public website. List new fund hosts to me.
  Read each site's Impressum. Small funds rarely publish: record the search in `searched:`. No asset ranking
  (user 2026-10-22): funds are picked by name. ATIOZ's segment filter is client-side only: do not request `?segment=`.
- pksbb.ch: robots.txt `Disallow: *`; fetched only under my explicit permission (`ROBOTS_OVERRIDE` in
  `collectors/common.py`, logged in `logs/robots_override.log`).

## Network allowlist (sandbox)

Hosts in use: fedlex.data.admin.ch, www.fedlex.admin.ch, sozialversicherungen.admin.ch, www.bsv.admin.ch,
www.oak-bv.admin.ch, www.ahv-iv.ch, entscheidsuche.ch, files.entscheidsuche.ch, www.bvger.ch, huggingface.co,
github.com, zenodo.org, faq.bsv.admin.ch, datasets-server.huggingface.co, api.github.com, www.atioz.ch, www.aufsichtbern.ch,
www.zbsa.ch, www.bsabb.ch, www.as-so.ch, www.asfip-ge.ch, www.bvsa.ch, aeis.ch, www.feas-fias-svs.ch, mcp.opencaselaw.ch, plus
one host per pension fund. Tell me before using a new host.

## Manifest

`meta/manifest.jsonl` has one line per file. Fields: `id, source, doc_type, title, lang, url, retrieved_at, sha256, path_raw,
path_text, sr_number (if any), valid_from, valid_to, date_published, licence_note, parent_id`.

`doc_type` is one of: `statute, ordinance, treaty, dispatch, directive, circular, bulletin,
leaflet, decision, fund_regulation, fund_report, fund_register, benchmark_seed` (`fund_register` = Art. 48 BVG
register lists, `fund_report` = fund annual reports and statistics).
