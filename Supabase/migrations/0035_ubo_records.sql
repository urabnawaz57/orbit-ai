-- File: 0035_ubo_records.sql
-- Purpose: Ultimate Beneficial Ownership tracking (FATF R.24)
-- Version: 1.0.0

CREATE TABLE IF NOT EXISTS public.ubo_records (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    company_name TEXT NOT NULL,
    shareholder_name TEXT NOT NULL,
    shareholder_country TEXT,
    ownership_pct NUMERIC(5,2) NOT NULL CHECK (ownership_pct > 0 AND ownership_pct <= 100),
    is_pep BOOLEAN DEFAULT FALSE,
    sanctions_check_status TEXT DEFAULT 'pending'
        CHECK (sanctions_check_status IN ('pending','clear','match','review')),
    sanctions_match_score NUMERIC(5,4),
    sanctions_matched_name TEXT,
    source_of_funds TEXT,
    verified BOOLEAN DEFAULT FALSE,
    verified_by UUID REFERENCES public.users(id) ON DELETE SET NULL,
    verified_at TIMESTAMPTZ,
    audit_hash TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_ubo_user ON public.ubo_records(user_id);
CREATE INDEX IF NOT EXISTS idx_ubo_company ON public.ubo_records(company_name);
CREATE INDEX IF NOT EXISTS idx_ubo_status ON public.ubo_records(sanctions_check_status);

ALTER TABLE public.ubo_records ENABLE ROW LEVEL SECURITY;