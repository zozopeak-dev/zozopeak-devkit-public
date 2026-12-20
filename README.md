# Zozopeak Devkit

Offline Python tools for reviewing HTML exports and drafting research briefs from saved RSS or Atom feeds. Uses only the Python 3.10+ standard library. The tools do not visit websites or publish content.

## Review local HTML

Put `page.html` beside `manifest.json`, with a manifest such as:

```json
{"pages":[{"file":"page.html","url":"https://example.org/page"}]}
```

```sh
python3 automation.py lint manifest.json --out review.json
python3 automation.py diff before.json after.json --out changes.json
```

The checks cover page titles, descriptions, H1s, canonical links and JSON-LD syntax. They do not tell you whether a page is indexed or eligible for rich results.

## Review a saved feed

Provide a local feed file and config. A config entry needs an `id`, `enabled`, `permission_basis`, and an `item_hosts` list. Feed items are stored in a local SQLite inbox for review. The tools do not copy article bodies.

```sh
python3 zozo.py rss --manifest sources.json --source sample --input sample.rss --db inbox.sqlite --out ingest.json
python3 automation.py briefs feed-items.json --out briefs.json
```

The `briefs` command accepts a JSON list of saved feed items (or an object with an `items` array) and writes review prompts, not publish-ready copy.
