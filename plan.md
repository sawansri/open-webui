## Plan: Add Lemonade Server as a Formal Connection to Open WebUI

### Goal
Add a first-class Lemonade Server connection (OpenAI-compatible) alongside existing OpenAI and Ollama connections, so admins can configure Lemonade independently of the “Direct Connections” user feature.

### Key Findings (Repo Investigation)
- **Connection types today:** OpenAI-compatible and Ollama are handled as dedicated server-side routers with admin configuration:
	- Backend routers: [backend/open_webui/routers/openai.py](backend/open_webui/routers/openai.py) and [backend/open_webui/routers/ollama.py](backend/open_webui/routers/ollama.py)
	- Admin UI: [src/lib/components/admin/Settings/Connections.svelte](src/lib/components/admin/Settings/Connections.svelte)
- **Direct Connections** are a separate user-facing feature toggled by `ENABLE_DIRECT_CONNECTIONS` in config, not a formal connection type.
- **Model aggregation** is centralized in [backend/open_webui/utils/models.py](backend/open_webui/utils/models.py) (`get_all_base_models()` merges OpenAI + Ollama + Functions).
- **Frontend model typing** assumes `owned_by: 'openai' | 'ollama' | 'arena'` in [src/lib/stores/index.ts](src/lib/stores/index.ts).

### Proposed Approach
Create a **Lemonade connection type** that mirrors OpenAI connections but is separate in config/UI and appears explicitly in model metadata (e.g., `owned_by: 'lemonade'` and `connection_type: 'lemonade'`). Lemonade is OpenAI-compatible, so requests can reuse the OpenAI request pipeline with minimal differences, but still be configured and surfaced as its own provider.

---

## Implementation Plan

### Phase 0 — Decide on routing strategy
**Option A (Recommended):** Add a dedicated `routers/lemonade.py` that wraps OpenAI-compatible logic, keeping the OpenAI router unchanged while making Lemonade a first-class provider.
**Option B:** Extend the OpenAI router to accept a `provider=lemonade` mode and separate configs. This reduces duplication but increases coupling.

Recommendation: **Option A** to keep clear separation, align with existing Ollama/OpenAI patterns, and simplify UI + config plumbing.

---

### Phase 1 — Backend config & app state
Add Lemonade config entries (mirroring OpenAI/Ollama patterns):
- `ENABLE_LEMONADE_API` (PersistentConfig)
- `LEMONADE_API_BASE_URLS` (list; default `http://localhost:8000/api/v1` from Lemonade docs)
- `LEMONADE_API_KEYS` (optional; depends on Lemonade auth)
- `LEMONADE_API_CONFIGS` (per-URL config: enable/disable, tags, allowed models, headers)

Add discovery config entries (for Lemonade UDP beacon):
- `ENABLE_LEMONADE_DISCOVERY` (PersistentConfig; default false)
- `LEMONADE_DISCOVERY_PORT` (fixed to 8000; consider constant, not user-editable)
- `LEMONADE_DISCOVERY_TTL_SECONDS` (cache expiry for discovered servers)

Files to update:
- [backend/open_webui/config.py](backend/open_webui/config.py): add PersistentConfig definitions
- [backend/open_webui/main.py](backend/open_webui/main.py): attach to `app.state.config.*`, initialize `app.state.LEMONADE_MODELS`
- [backend/open_webui/constants.py](backend/open_webui/constants.py): add Lemonade-specific error messages

---

### Phase 2 — Lemonade router (OpenAI-compatible)
Create [backend/open_webui/routers/lemonade.py](backend/open_webui/routers/lemonade.py) with endpoints paralleling OpenAI/Ollama config APIs:
- `GET /api/lemonade/config`
- `POST /api/lemonade/config/update`
- `POST /api/lemonade/verify` (test `/models` or `/chat/completions` probe)
- `GET /api/lemonade/models` (fetch and cache model list)
- `POST /api/lemonade/chat/completions` (streaming supported)
- `POST /api/lemonade/embeddings`

Add discovery endpoints:
- `GET /api/lemonade/discovery` (list discovered endpoints)
- `POST /api/lemonade/discovery/refresh` (trigger manual refresh)
- `POST /api/lemonade/discovery/add` (promote a discovered endpoint into `LEMONADE_API_BASE_URLS`)

Implementation notes:
- Reuse `openai.get_headers_and_cookies()` and `apply_model_params_to_body_openai()`.
- Use Lemonade base URL + `/models` and `/chat/completions` paths (per Lemonade docs).
- Support `auth_type`, `headers`, and `enable` flags as in OpenAI configs.
- Discovery uses Lemonade UDP beacon (from server.cpp):
	- Lemonade broadcasts JSON to UDP port 8000 when running on RFC1918 IPs and not started with `--no-broadcast`.
	- Payload pattern: `{ "service": "lemonade", "hostname": "<host>", "url": "http://<ip>:<port>/api/v1/" }`.
	- Receiver should trust **sender IP** for host and use payload URL only to extract the port/path.
	- Filter to private RFC1918 IPs only.
	- Keep a TTL cache to avoid stale entries.

---

### Phase 3 — Model aggregation & metadata
Update model fetch to include Lemonade:
- Add `fetch_lemonade_models()` and include in `get_all_base_models()` in [backend/open_webui/utils/models.py](backend/open_webui/utils/models.py).
- Set `owned_by: 'lemonade'` and `connection_type: 'lemonade'` for UI labels/filtering.

Potential cross-cutting updates:
- Update model type unions and any `owned_by` checks in frontend:
	- [src/lib/stores/index.ts](src/lib/stores/index.ts): extend `owned_by` type to include `lemonade`.
	- Any UI conditions checking `owned_by === 'ollama'` or `openai` may need to include `lemonade` or ignore it gracefully.

---

### Phase 4 — Admin UI configuration
Add a Lemonade section in the Connections admin page:
- Duplicate OpenAI connection management patterns in:
	- [src/lib/components/admin/Settings/Connections.svelte](src/lib/components/admin/Settings/Connections.svelte)
	- [src/lib/components/admin/Settings/Connections](src/lib/components/admin/Settings/Connections)
		- Add `LemonadeConnection.svelte` mirroring `OpenAIConnection.svelte` with provider labeling.
- Add corresponding API helpers in:
	- [src/lib/apis/lemonade/index.ts](src/lib/apis/lemonade/index.ts)
	- Update [src/lib/constants.ts](src/lib/constants.ts) with `LEMONADE_API_BASE_URL`

Outcome: admins can configure Lemonade servers independently of OpenAI or Direct Connections.

Add Discovery UI in Connections:
- A “Discover Lemonade Servers” button and list of discovered endpoints.
- Each entry shows hostname, sender IP, inferred URL, last seen time.
- Provide “Add” action to promote to managed Lemonade connections.
- Gate UI by `ENABLE_LEMONADE_DISCOVERY` (admin-only).

---

### Phase 5 — Docs and UX
- Add a short guide in [docs/README.md](docs/README.md) or [README.md](README.md):
	- Lemonade setup, default URL, auth expectations
	- Difference between Lemonade formal connections vs Direct Connections

---

### Phase 6 — Tests/Validation
- Add minimal integration checks (if existing test patterns allow):
	- Config endpoint returns Lemonade settings
	- `/api/lemonade/verify` works for a mock endpoint
	- Model list aggregation includes Lemonade models

---

## Suggestions / Design Notes
1. **Keep Lemonade separate from OpenAI** even though it is compatible — this enables provider-specific defaults (URL, headers, tags, analytics).
2. **Expose `auth_type` and `headers`** in Lemonade configs to support private deployments and reverse proxies.
3. **Tag models** with `connection_type: 'lemonade'` and include `tags` array to enable filtering in the UI.
4. **Backwards compatibility:** no changes to existing OpenAI or Direct Connections flows; Lemonade should be additive.
5. **Minimal UI changes:** reuse OpenAI connection component and modal, but label as “Lemonade Server”.
6. **Discovery is opt-in and admin-only:** default off, explicit toggle in admin settings, and never auto-add.
7. **Trust boundary:** accept only RFC1918 source IPs; use UDP sender IP as canonical host; ignore payload host except for port/path.
8. **Security/abuse mitigation:** TTL cache, rate limiting, and allowlist option if needed.

If you want, I can proceed with the implementation using this plan.
