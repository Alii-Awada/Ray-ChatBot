-- Phase 1 schema. Idempotent; run as the database owner by `python -m ingestion init-db`
-- (infrastructure/shared/database.py: apply_schema). The RLS table list below must match
-- TENANT_TABLES there; tests/integration check every tenant table has the policy.
-- Embedding dimension is templated as {dim}; changing the embedding model to one with a
-- different dimension requires a re-embed migration (the model name is stored per row).

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS documents (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id     text NOT NULL,
    url           text NOT NULL,
    title         text NOT NULL DEFAULT '',
    language      text NOT NULL DEFAULT 'en',
    content_hash  text NOT NULL,
    fetched_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, url)
);

CREATE TABLE IF NOT EXISTS chunks (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       text NOT NULL,
    document_id     uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index     int  NOT NULL,
    url             text NOT NULL,
    title           text NOT NULL DEFAULT '',
    section_path    text NOT NULL DEFAULT '',
    language        text NOT NULL DEFAULT 'en',
    content         text NOT NULL,
    content_hash    text NOT NULL,
    embedding       vector({dim}) NOT NULL,
    embedding_model text NOT NULL,
    -- 'simple' config: no stemming, works the same for EN and FR. Trade-off documented in ADR-0001.
    tsv tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('simple', coalesce(title, '') || ' ' || coalesce(section_path, '')), 'A')
        || setweight(to_tsvector('simple', content), 'B')
    ) STORED,
    UNIQUE (tenant_id, document_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS chunks_tenant_idx ON chunks (tenant_id);
CREATE INDEX IF NOT EXISTS chunks_tsv_idx ON chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS chunks_embedding_idx ON chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS conversations (
    id               uuid PRIMARY KEY,
    tenant_id        text NOT NULL,
    user_id          uuid NOT NULL,
    manifest_version int  NOT NULL,
    status           text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    last_seq         int  NOT NULL DEFAULT 0,
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),
    archived_at      timestamptz
);
CREATE INDEX IF NOT EXISTS conversations_tenant_idx ON conversations (tenant_id);

CREATE TABLE IF NOT EXISTS messages (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id        text NOT NULL,
    conversation_id  uuid NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    seq              int,
    role             text NOT NULL CHECK (role IN ('user', 'assistant')),
    content          text NOT NULL,
    status           text NOT NULL DEFAULT 'complete' CHECK (status IN ('complete', 'failed')),
    citations        jsonb NOT NULL DEFAULT '[]'::jsonb,
    grounded         boolean,
    model            text,
    created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS messages_conv_idx ON messages (conversation_id, created_at);

CREATE TABLE IF NOT EXISTS feedback (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id   text NOT NULL,
    message_id  uuid NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    rating      smallint NOT NULL CHECK (rating IN (-1, 1)),
    comment     text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (message_id)
);

-- Tokens per assistant reply. No foreign keys: usage survives conversation deletion.
CREATE TABLE IF NOT EXISTS token_usage (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id         text NOT NULL,
    conversation_id   uuid NOT NULL,
    message_id        uuid,
    model             text NOT NULL,
    prompt_tokens     int  NOT NULL CHECK (prompt_tokens >= 0),
    completion_tokens int  NOT NULL CHECK (completion_tokens >= 0),
    created_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS token_usage_tenant_idx ON token_usage (tenant_id, created_at);

-- Products found on the tenant's pages (product markup: data-sku/data-id, data-name,
-- data-price). They live and die with their page: pruning a document removes its products.
CREATE TABLE IF NOT EXISTS catalog_items (
    tenant_id    text NOT NULL,
    sku          text NOT NULL,
    document_id  uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    name         text NOT NULL,
    price        numeric(12, 2) NOT NULL CHECK (price >= 0),
    url          text NOT NULL,
    page_title   text NOT NULL DEFAULT '',
    category     text NOT NULL DEFAULT '',
    updated_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, sku)
);
ALTER TABLE catalog_items ADD COLUMN IF NOT EXISTS category text NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS catalog_items_url_idx ON catalog_items (tenant_id, url);

-- Upgrade databases created before the layered conversation model (ADR-0005).
-- Idempotent; run as the owner/superuser like the rest of this file.
ALTER TABLE conversations ADD COLUMN IF NOT EXISTS user_id uuid;
UPDATE conversations SET user_id = id WHERE user_id IS NULL;
ALTER TABLE conversations ALTER COLUMN user_id SET NOT NULL;
ALTER TABLE conversations ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'active'
    CHECK (status IN ('active', 'archived'));
ALTER TABLE conversations ADD COLUMN IF NOT EXISTS last_seq int NOT NULL DEFAULT 0;
ALTER TABLE conversations ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE conversations ADD COLUMN IF NOT EXISTS archived_at timestamptz;
CREATE INDEX IF NOT EXISTS conversations_user_idx
    ON conversations (tenant_id, user_id, updated_at DESC);

ALTER TABLE messages ADD COLUMN IF NOT EXISTS seq int;
ALTER TABLE messages ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'complete'
    CHECK (status IN ('complete', 'failed'));
UPDATE messages m SET seq = s.rn
  FROM (SELECT id, row_number() OVER (PARTITION BY conversation_id ORDER BY created_at, id) AS rn
          FROM messages) s
 WHERE m.id = s.id AND m.seq IS NULL;
UPDATE conversations c SET last_seq = m.max_seq
  FROM (SELECT conversation_id, max(seq) AS max_seq FROM messages GROUP BY conversation_id) m
 WHERE c.id = m.conversation_id AND c.last_seq < m.max_seq;
ALTER TABLE messages ALTER COLUMN seq SET NOT NULL;
-- Chronological order per conversation; also rejects two concurrent writers.
CREATE UNIQUE INDEX IF NOT EXISTS messages_conv_seq_idx ON messages (conversation_id, seq);

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'messages' AND column_name = 'prompt_tokens'
    ) THEN
        INSERT INTO token_usage (tenant_id, conversation_id, message_id, model,
                                 prompt_tokens, completion_tokens, created_at)
        SELECT tenant_id, conversation_id, id, coalesce(model, ''),
               coalesce(prompt_tokens, 0), coalesce(completion_tokens, 0), created_at
          FROM messages
         WHERE role = 'assistant' AND (prompt_tokens IS NOT NULL OR completion_tokens IS NOT NULL);
        ALTER TABLE messages DROP COLUMN prompt_tokens, DROP COLUMN completion_tokens;
    END IF;
END $$;

-- Row-level security: every tenant-scoped table is filtered by the per-transaction
-- setting app.tenant_id (set by Database.tenant_tx / tenant_transaction). FORCE applies the
-- policy to the table owner too; superusers still bypass RLS, so the app must connect
-- as a non-superuser role (created by infra/db/init.sh).
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['documents', 'chunks', 'conversations', 'messages', 'feedback',
                                 'token_usage', 'catalog_items'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        IF NOT EXISTS (
            SELECT 1 FROM pg_policies WHERE tablename = t AND policyname = 'tenant_isolation'
        ) THEN
            EXECUTE format(
                'CREATE POLICY tenant_isolation ON %I
                   USING (tenant_id = current_setting(''app.tenant_id'', true))
                   WITH CHECK (tenant_id = current_setting(''app.tenant_id'', true))', t);
        END IF;
    END LOOP;
END $$;
