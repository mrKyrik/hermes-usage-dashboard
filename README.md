# Hermes Usage Dashboard

OpenRouter **Activity**-style token/request statistics for Hermes Agent — inside the desktop app.

![Dashboard](screenshots/dashboard.png)

Shows, from your local `state.db` (read-only):

- KPI cards: estimated cost, API requests, token volume, cache-hit rate, blended $/1M tokens, sessions/messages/tool calls — each vs. the previous period
- Daily token volume bars, top models / providers / sources, and a per-model detail table
- A status-bar chip (`tok: …`) with today's token total; click it to open the page

The plugin UI is in Turkish; the data layer is locale-neutral.

## Install

From the Hermes plugin catalog (once listed):

```
hermes plugins install hermes-usage-dashboard
hermes plugins enable hermes-usage-dashboard
```

Or from this repository directly:

```
hermes plugins install https://github.com/mrKyrik/hermes-usage-dashboard
hermes plugins enable hermes-usage-dashboard
```

Then reload desktop plugins (⌘K → **Reload desktop plugins**) and, if needed, turn on
**Token Kullanımı** under Settings → Plugins. A **Token Kullanımı** row appears in the sidebar.

## Disclosure (what it touches)

- **Reads:** the active Hermes home's `state.db` only (`sessions`, `session_model_usage`,
  `messages`), opened read-only (`mode=ro`). Nothing is ever written to it.
- **Network:** none. No telemetry, no external calls, no update checks.
- **Credentials:** none read or stored; no API keys required.
- **Shell / background processes:** none in the plugin.
- **Surfaces used:** dashboard backend API (`dashboard/plugin_api.py`, FastAPI router)
  and the Desktop plugin SDK (`desktop/plugin.js`: one route/page, one sidebar nav row,
  one palette command, one status-bar chip). No Hermes core code is patched.

## Development

- `dashboard/plugin_api.py` — statistics queries (`/health`, `/summary`, `/sessions`, `/logs`)
- `desktop/plugin.js` — the desktop page, built with `jsx()` calls against `@hermes/plugin-sdk`
- Validate before pushing: `hermes plugins validate . --install-deps`

MIT licensed.
