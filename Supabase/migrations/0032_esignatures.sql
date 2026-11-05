-- File: 0032_esignatures.sql
-- Purpose: e-signature records (eIDAS-aligned)
-- Version: 1.0.0

CREATE TABLE IF NOT EXISTS public.esignatures (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    transaction_id UUID REFERENCES public.transactions(id) ON DELETE SET NULL,
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    document_hash TEXT NOT NULL,
    signature_hash TEXT NOT NULL,
    level TEXT NOT NULL CHECK (level IN ('SES', 'AES', 'QES')),
    signer_email TEXT,
    signed_at TIMESTAMPTZ NOT NULL,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_esign_tx ON public.esignatures(transaction_id);
CREATE INDEX IF NOT EXISTS idx_esign_user ON public.esignatures(user_id);
CREATE INDEX IF NOT EXISTS idx_esign_doc_hash ON public.esignatures(document_hash);

ALTER TABLE public.esignatures ENABLE ROW LEVEL SECURITY;
