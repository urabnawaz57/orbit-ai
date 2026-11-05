-- File: 0034_billing.sql
-- Purpose: Invoices table (fee model persistence)
-- Version: 1.0.0

CREATE TABLE IF NOT EXISTS public.invoices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    invoice_number TEXT NOT NULL UNIQUE,
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    transaction_id UUID REFERENCES public.transactions(id) ON DELETE SET NULL,
    feature TEXT NOT NULL CHECK (feature IN ('ai_docs','compliance','combined')),
    count INTEGER NOT NULL CHECK (count > 0),
    billable_count INTEGER NOT NULL CHECK (billable_count >= 0),
    free_applied INTEGER NOT NULL DEFAULT 0,
    currency TEXT NOT NULL,
    subtotal_cents BIGINT NOT NULL CHECK (subtotal_cents >= 0),
    vat_cents BIGINT NOT NULL DEFAULT 0 CHECK (vat_cents >= 0),
    vat_rate TEXT DEFAULT '0.00',
    total_cents BIGINT NOT NULL CHECK (total_cents >= 0),
    country_code TEXT,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft','issued','paid','void','refunded')),
    issued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    paid_at TIMESTAMPTZ,
    metadata JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_invoices_user ON public.invoices(user_id);
CREATE INDEX IF NOT EXISTS idx_invoices_tx ON public.invoices(transaction_id);
CREATE INDEX IF NOT EXISTS idx_invoices_status ON public.invoices(status);
CREATE INDEX IF NOT EXISTS idx_invoices_issued ON public.invoices(issued_at DESC);

ALTER TABLE public.invoices ENABLE ROW LEVEL SECURITY;

SELECT table_name FROM information_schema.tables
WHERE table_schema = 'public' AND table_name = 'invoices';