-- File: 0033_opentimestamps.sql
-- Purpose: OpenTimestamps anchor records (.ots persist + upgrade)
-- Version: 1.0.0

CREATE TABLE IF NOT EXISTS public.ots_anchors (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID REFERENCES public.users(id) ON DELETE SET NULL,
    transaction_id UUID REFERENCES public.transactions(id) ON DELETE SET NULL,
    digest TEXT NOT NULL,
    ots_file_base64 TEXT NOT NULL,
    ots_format TEXT NOT NULL CHECK (ots_format IN ('ots_binary','json_envelope')),
    receipt_b64 TEXT,
    calendar_url TEXT,
    bitcoin_block BIGINT,
    bitcoin_block_hash TEXT,
    confirmations INTEGER,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','bitcoin_anchored','failed')),
    upgraded_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_ots_digest ON public.ots_anchors(digest);
CREATE INDEX IF NOT EXISTS idx_ots_tx ON public.ots_anchors(transaction_id);
CREATE INDEX IF NOT EXISTS idx_ots_status ON public.ots_anchors(status);

ALTER TABLE public.ots_anchors ENABLE ROW LEVEL SECURITY;
