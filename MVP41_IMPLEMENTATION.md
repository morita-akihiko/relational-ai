# MVP4.1 implementation record

## First synthetic slice — 2 January 2027

Baseline: `36f7d59a7e30d022bf0d91f377a5f5396b72b790`. Python 3.12,
Streamlit 1.36.0, OpenAI SDK 2.54.0, no API key. Baseline: 122 tests passed.
With the new startup and dialogue/repair tests: 124 tests passed.

```bash
MVP41_LOCAL_SYNTHETIC=1 python -m streamlit run mvp41_app.py --server.address 127.0.0.1
```

Use fictional inputs. Each browser session owns a temporary SQLite store, reused
across logical dialogue sessions in that browser session. Confirmed agreements
can frame later responses through the MVP4 controller. The dialogue stays in
browser-session state on the server. A new logical session opens a fresh
MVP3 session and carries unresolved repair within the browser session.

This slice treats each input as the current request and uses deterministic MVP4
responses. Model generation, durable history across application restarts,
real-data authentication and storage, and ChatGPT import are pending.
