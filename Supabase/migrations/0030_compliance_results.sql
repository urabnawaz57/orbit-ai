-- File: 0030_compliance_results.sql
-- Purpose: Compliance results (7 checks + SHA-256 hash)
-- Version: 1.0.0

CREATE TABLE IF NOT EXISTS public.compliance_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    transaction_id UUID NOT NULL REFERENCES public.transactions(id) ON DELETE CASCADE,
    ai_docs_analysis_id UUID REFERENCES public.document_analysis(id) ON DELETE SET NULL,
    sanctions_status TEXT NOT NULL CHECK (sanctions_status IN ('CLEAR','MATCH','REVIEW')),
    country_status TEXT NOT NULL CHECK (country_status IN ('CLEAR','BLOCKED','REVIEW')),
    dual_use_status TEXT NOT NULL CHECK (dual_use_status IN ('CLEAR','FLAGGED','REVIEW')),
    aml_status TEXT NOT NULL CHECK (aml_status IN ('CLEAR','FLAGGED')),
    pep_status TEXT NOT NULL CHECK (pep_status IN ('CLEAR','MATCH','REVIEW')),
    adverse_media_status TEXT NOT NULL CHECK (adverse_media_status IN ('CLEAR','FLAGGED','REVIEW')),
    export_control_status TEXT NOT NULL CHECK (export_control_status IN ('CLEAR','BLOCKED','REVIEW')),
    overall_status TEXT NOT NULL CHECK (overall_status IN ('CLEAR','REVIEW','FLAGGED','BLOCKED')),
    confidence NUMERIC(5,2) NOT NULL DEFAULT 0.00,
    audit_hash TEXT NOT NULL,
    previous_hash TEXT,
    checked_by UUID REFERENCES public.users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_compliance_results_tx ON public.compliance_results(transaction_id);
CREATE INDEX IF NOT EXISTS idx_compliance_results_created ON public.compliance_results(created_at DESC);

ALTER TABLE public.compliance_results ENABLE ROW LEVEL SECURITY;
