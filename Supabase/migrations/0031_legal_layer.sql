-- File: 0031_legal_layer.sql
-- Purpose: Terms acceptance + AI liability consent tracking
-- Version: 1.0.0

CREATE TABLE IF NOT EXISTS public.legal_acceptances (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    document_type TEXT NOT NULL CHECK (document_type IN (
        'terms', 'privacy', 'ai_disclaimer', 'escrow_agreement', 'data_processing'
    )),
    version TEXT NOT NULL,
    accepted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ip_address TEXT,
    user_agent TEXT,
    accepted_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_legal_user ON public.legal_acceptances(user_id);
CREATE INDEX IF NOT EXISTS idx_legal_doc_type ON public.legal_acceptances(document_type);

ALTER TABLE public.legal_acceptances ENABLE ROW LEVEL SECURITY;
