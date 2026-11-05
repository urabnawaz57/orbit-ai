-- File: 0029_ai_audit_log.sql
-- Purpose: AI Docs audit chain (SHA-256, append-only)
-- Version: 1.0.0

CREATE TABLE IF NOT EXISTS public.ai_audit_log (
    id BIGSERIAL PRIMARY KEY,
    transaction_id UUID REFERENCES public.transactions(id) ON DELETE SET NULL,
    actor_id UUID REFERENCES public.users(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    payload JSONB,
    previous_hash TEXT NOT NULL,
    hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_ai_audit_tx ON public.ai_audit_log(transaction_id);
CREATE INDEX IF NOT EXISTS idx_ai_audit_actor ON public.ai_audit_log(actor_id);
CREATE INDEX IF NOT EXISTS idx_ai_audit_created ON public.ai_audit_log(created_at);

CREATE OR REPLACE FUNCTION ai_audit_block_modifications()
RETURNS TRIGGER AS $BODY$
BEGIN
    RAISE EXCEPTION 'ai_audit_log is append-only';
END;
$BODY$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS ai_audit_no_update ON public.ai_audit_log;
CREATE TRIGGER ai_audit_no_update
BEFORE UPDATE ON public.ai_audit_log
FOR EACH ROW EXECUTE FUNCTION ai_audit_block_modifications();

DROP TRIGGER IF EXISTS ai_audit_no_delete ON public.ai_audit_log;
CREATE TRIGGER ai_audit_no_delete
BEFORE DELETE ON public.ai_audit_log
FOR EACH ROW EXECUTE FUNCTION ai_audit_block_modifications();

ALTER TABLE public.ai_audit_log ENABLE ROW LEVEL SECURITY;
