-- File: 0028_ai_docs_and_compliance.sql
-- Purpose: AI Docs (4) + Compliance (4) = 8 tables
-- Version: 1.0.0

CREATE TABLE IF NOT EXISTS public.document_uploads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    transaction_id UUID REFERENCES public.transactions(id) ON DELETE CASCADE,
    user_id UUID REFERENCES public.users(id) ON DELETE CASCADE,
    document_type TEXT NOT NULL CHECK (document_type IN ('commercial_invoice','packing_list','bill_of_lading')),
    file_url TEXT NOT NULL,
    file_sha256 TEXT NOT NULL,
    file_size_bytes BIGINT NOT NULL,
    status TEXT NOT NULL DEFAULT 'uploaded' CHECK (status IN ('uploaded','parsing','parsed','failed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.document_analysis (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    transaction_id UUID REFERENCES public.transactions(id) ON DELETE CASCADE,
    document_upload_id UUID REFERENCES public.document_uploads(id) ON DELETE CASCADE,
    document_identifier TEXT,
    document_issue_date DATE,
    document_type_code TEXT,
    document_currency_code TEXT,
    seller_name TEXT,
    seller_address TEXT,
    buyer_name TEXT,
    buyer_address TEXT,
    consignee_name TEXT,
    notify_party_name TEXT,
    goods_description TEXT,
    hs_code TEXT,
    quantity NUMERIC,
    unit_of_measure TEXT,
    gross_weight NUMERIC,
    net_weight NUMERIC,
    number_of_packages INTEGER,
    package_type_code TEXT,
    invoice_line_amount BIGINT,
    total_invoice_amount BIGINT,
    incoterms TEXT,
    port_of_loading TEXT,
    port_of_discharge TEXT,
    transport_mode_code TEXT,
    confidence_score NUMERIC(5,2) DEFAULT 0.00,
    is_verified BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.document_line_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_analysis_id UUID REFERENCES public.document_analysis(id) ON DELETE CASCADE,
    line_number INTEGER NOT NULL,
    hs_code TEXT,
    description TEXT,
    quantity NUMERIC,
    unit_price BIGINT,
    line_amount BIGINT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.cross_validation_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    transaction_id UUID REFERENCES public.transactions(id) ON DELETE CASCADE,
    check_number INTEGER NOT NULL,
    check_name TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('info','warning','critical')),
    status TEXT NOT NULL CHECK (status IN ('pass','fail','review')),
    message TEXT,
    details JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.compliance_checks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    transaction_id UUID REFERENCES public.transactions(id) ON DELETE CASCADE,
    ai_docs_analysis_id UUID REFERENCES public.document_analysis(id) ON DELETE SET NULL,
    overall_status TEXT NOT NULL CHECK (overall_status IN ('CLEAR','FLAGGED','REVIEW','BLOCKED')),
    confidence_score NUMERIC(5,2) DEFAULT 0.00,
    audit_hash TEXT,
    checked_by UUID REFERENCES public.users(id),
    checked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.sanctions_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    compliance_check_id UUID REFERENCES public.compliance_checks(id) ON DELETE CASCADE,
    party_type TEXT NOT NULL,
    party_name TEXT NOT NULL,
    match_score NUMERIC(5,2),
    matched_entity JSONB,
    status TEXT NOT NULL CHECK (status IN ('CLEAR','MATCH','REVIEW')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.aml_patterns (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    compliance_check_id UUID REFERENCES public.compliance_checks(id) ON DELETE CASCADE,
    pattern_type TEXT NOT NULL,
    risk_level TEXT NOT NULL CHECK (risk_level IN ('low','medium','high')),
    details JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.dual_use_matches (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    compliance_check_id UUID REFERENCES public.compliance_checks(id) ON DELETE CASCADE,
    hs_code TEXT,
    category TEXT,
    export_license_required BOOLEAN DEFAULT FALSE,
    source_list TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE public.document_uploads ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_analysis ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_line_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.cross_validation_results ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.compliance_checks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.sanctions_results ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.aml_patterns ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.dual_use_matches ENABLE ROW LEVEL SECURITY;

CREATE INDEX IF NOT EXISTS idx_doc_uploads_tx ON public.document_uploads(transaction_id);
CREATE INDEX IF NOT EXISTS idx_doc_analysis_tx ON public.document_analysis(transaction_id);
CREATE INDEX IF NOT EXISTS idx_compliance_tx ON public.compliance_checks(transaction_id);
CREATE INDEX IF NOT EXISTS idx_sanctions_check ON public.sanctions_results(compliance_check_id);
