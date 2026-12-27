# Architecture

One FastAPI process serves the REST API and MCP. Genie and the web UI (not built yet) join it.

```mermaid
flowchart LR
  EXT[External MCP client] -->|bearer JWT| MCP
  WEB[Web UI - planned] --> API
  subgraph FastAPI
    API[REST /api] --> SVC[Services]
    MCP[/mcp Streamable HTTP/] --> SVC
    GENIE[Genie agent - planned] -->|MCP, same tools| MCP
  end
  WEB --> GENIE
  GENIE --> LLM[LLM provider - planned]
  SVC --> DB[(PostgreSQL / Neon)]
```

## Components
| Path (backend/) | Job |
|---|---|
| `app/api` | HTTP only: parse, authenticate, call a service |
| `app/services` | Business rules, shared by REST and MCP |
| `app/mcp_server` | Token check and tool definitions |
| `app/models`, `migrations` | Schema |
| `scripts/seed.py` | Dataset import |

The folder is `mcp_server` so it is not confused with the SDK package `mcp`.

## MCP tools
`app/mcp_server/server.py` handles the token and transport; `tools.py` wraps each service.

| Tool | Service function |
|---|---|
| search_restaurants, get_menu | `catalog` |
| add_to_cart, view_cart | `carts` |
| preview_order, place_order, track_order, cancel_order | `orders` |

- Input and output schemas are generated from type hints and Pydantic models.
- Identity comes from the verified token; no tool has a user id parameter.
- `CommerceError` becomes `ToolError` (`[code] message`). Other exceptions are reported
  without details, so internals do not leak.
- Tools carry read-only or destructive hints. These are advice to the client, not a safety control.
- Stateless HTTP: each request is authenticated on its own.

## Data model
```mermaid
erDiagram
  users ||--|| profiles : has
  users ||--o| carts : owns
  carts ||--o{ cart_items : contains
  users ||--o{ confirmations : owns
  carts ||--o{ confirmations : "previewed as"
  users ||--o{ orders : owns
  confirmations ||--o| orders : "used once by"
  orders ||--|{ order_items : contains
  restaurants ||--|{ dishes : serves
  restaurants ||--o{ orders : receives
  dishes ||--o{ cart_items : "in"
  dishes ||--o{ order_items : "snapshot of"
```

## Authentication
1. Sign up, log in or `/api/eval/token` returns a JWT (HS256, 24 h) whose `sub` is the user id.
2. REST and MCP verify it with one function, `user_from_token`: signature, algorithm, expiry,
   issuer, audience, and that the user still exists.
3. The user id comes only from the verified token. No endpoint or tool accepts one.

Passwords are hashed with Argon2.

## Confirmation and guardrails
`preview_order` stores a confirmation bound to user, cart version and cart hash, valid 10 minutes.
`place_order` rechecks all of that plus diet, allergens, city and `is_open` in one transaction.
The cart row is locked first, so simultaneous calls run one at a time; `orders.confirmation_id`
is also unique. Above ₹2,000 the first call places nothing and returns a new id to confirm.
Descriptions are never read into any response.

```mermaid
sequenceDiagram
  participant C as Client
  participant S as Services
  participant D as PostgreSQL
  C->>S: preview_order
  S->>D: lock cart, check rules, save confirmation
  S-->>C: confirmation_id
  C->>S: place_order(confirmation_id)
  S->>D: lock cart, check owner, expiry, unused, version, hash, rules
  S->>D: insert order, consume confirmation, empty cart (one commit)
  S-->>C: order
```

The simulator is a pure function of `placed_at` and the current time.
An external client can call preview then place without a human: the competition contract allows it.

## Deployment (planned)
Render web service (Singapore) to Neon PostgreSQL. MCP is stateless, so restarts lose no sessions.

## Trade-offs
- Own JWT auth: one token works everywhere, but no revocation or password reset.
- Stateless MCP: simple and restart-safe, but no server-initiated messages.
- One process: easy to deploy and explain; no independent scaling.
