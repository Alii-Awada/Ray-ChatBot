# ADR-0005: Layered conversation model (domain, application, infrastructure, presentation)

Status: accepted · Date: 2026-12-01

## Context
ADR-0004 split the code into bounded contexts with three layers, but the conversation
context had no domain model: a `ConversationStore` wrote rows, and the HTTP route
orchestrated the turn (history, persist user message, run the model, persist the reply).
Business rules (ownership, ordering, state) lived nowhere, and a failure after the user
message was stored left it unanswered in the next turn's context.

## Decision
- **Domain** (`chatbot/domain/conversation`): the `Conversation` aggregate root with the
  `Message` entity; value objects `User`, `TokenUsage`, `ChatbotConfiguration`,
  `CitationRef`, `Feedback`; domain events (`ConversationStarted`, `MessagePosted`,
  `MessageFailed`, `ConversationArchived`, `ConversationDeleted`, ids only, no content);
  repository interfaces; the `select_context` domain service. Invariants: a conversation
  belongs to one user in one tenant; messages are created only through it, numbered by
  `seq` with non-decreasing timestamps; an archived conversation takes no messages; an
  assistant reply answers a user message of the same conversation; transitions are
  checked (active → archived; complete → failed, user messages only).
- **Application**: commands (`CreateConversation`, `SendMessage`, `ArchiveConversation`,
  `DeleteConversation`, `SubmitFeedback`) and queries (`GetConversation`,
  `ListConversations`, `GetConversationHistory`), with ports `UnitOfWork`,
  `ChatCompletionService`, `CurrentUserService`, `TokenUsageService`,
  `DomainEventPublisher`, `ChatbotCatalog`.
- `SendMessage` runs in two phases. First, synchronously, it validates the request, loads
  the conversation, checks ownership and state, commits the user message, and loads the
  context. Errors here become 4xx. Then it streams the completion, stores the reply,
  records token usage and returns. A failure, or a client disconnect, after the user
  message is committed triggers a compensating transaction that marks the message
  `failed`. The message stays in the history, visibly failed, and is never sent to the
  model again. Token usage is recorded best-effort after the reply is stored.
- **Infrastructure**: `PgUnitOfWork` over `Database.tenant_transaction`, Postgres
  repositories, `PgTokenUsageService` (`token_usage` table, RLS),
  `LoggingEventPublisher`.
- **Presentation** (`packages/chatbot-core/chatbot/presentation/http`): DTOs, session
  authentication, one exception-mapping table, SSE, thin controllers. The widget API
  (`/v1/*`) is unchanged on the wire. A new `/api/conversations` REST API is
  authenticated by the same origin-bound session token.
- **Users**: visitors are anonymous in Phase 1. A "user" is the visitor id minted per
  widget session (the `uid` JWT claim). Another visitor's or tenant's conversation answers
  404.
- **AI provider**: `ChatCompletionService` is satisfied by the `Orchestrator`, which is
  provider-agnostic. Providers are swapped behind `ChatProvider` in the llm context
  (Ollama today). No OpenAI or Azure adapters are added: Ollama is the only runtime
  (ADR-0002).
- **Not done**: `UpdateChatbotConfiguration`. A chatbot's configuration is its tenant
  manifest, kept as code in YAML. Editing it at runtime needs an admin identity, which
  Phase 1 does not have.

## Consequences
- Schema: `conversations` gets `user_id`, `status`, `last_seq`, `updated_at` and
  `archived_at`; `messages` gets `seq` (unique per conversation) and `status`; the new
  table `token_usage` (RLS) takes over the token columns removed from `messages`. The
  upgrade in `schema.sql` is idempotent and backfills existing rows.
- Session tokens carry `uid`, so tokens issued before this change are rejected. They are
  short-lived, so this only forces a new session.
- Use cases are tested without a database through in-memory adapters, and the HTTP tests
  cover the REST lifecycle and visitor/tenant isolation.
