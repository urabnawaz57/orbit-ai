CREATE TABLE IF NOT EXISTS public.payment_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    plan_id TEXT NOT NULL,
    plan_name TEXT NOT NULL,
    amount_pkr INTEGER NOT NULL,
    method TEXT NOT NULL,
    transaction_id TEXT NOT NULL,
    screenshot_url TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    admin_note TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    reviewed_at TIMESTAMPTZ
);

ALTER TABLE public.payment_requests
    ADD COLUMN IF NOT EXISTS amount_pkr INTEGER,
    ADD COLUMN IF NOT EXISTS screenshot_url TEXT,
    ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS public.support_threads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    subject TEXT NOT NULL DEFAULT 'Support',
    status TEXT NOT NULL DEFAULT 'open',
    unread_admin INTEGER NOT NULL DEFAULT 0,
    unread_user INTEGER NOT NULL DEFAULT 0,
    last_message_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.support_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id UUID NOT NULL REFERENCES public.support_threads(id) ON DELETE CASCADE,
    sender TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE public.support_messages
    ADD COLUMN IF NOT EXISTS attachment_path TEXT;

CREATE TABLE IF NOT EXISTS public.notifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    link TEXT,
    read BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE public.payment_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.support_threads ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.support_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.notifications ENABLE ROW LEVEL SECURITY;

INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES
    ('payment-proofs', 'payment-proofs', false, 10485760, ARRAY['image/png', 'image/jpeg', 'image/webp']),
    ('support-attachments', 'support-attachments', false, 5242880, ARRAY['image/png', 'image/jpeg', 'image/webp'])
ON CONFLICT (id) DO UPDATE SET
    public = false,
    file_size_limit = EXCLUDED.file_size_limit,
    allowed_mime_types = EXCLUDED.allowed_mime_types;

CREATE TABLE IF NOT EXISTS public.scan_consumptions (
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    analysis_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, analysis_id)
);

ALTER TABLE public.scan_consumptions ENABLE ROW LEVEL SECURITY;

CREATE OR REPLACE FUNCTION public.create_trial_profile()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    INSERT INTO public.users (id, email, full_name, company_name, plan, scans_used, scans_limit)
    VALUES (
        NEW.id,
        NEW.email,
        COALESCE(NULLIF(NEW.raw_user_meta_data->>'full_name', ''),
                 NULLIF(NEW.raw_user_meta_data->>'name', ''),
                 split_part(NEW.email, '@', 1)),
        COALESCE(NEW.raw_user_meta_data->>'company_name', ''),
        'free_trial',
        0,
        15
    )
    ON CONFLICT (id) DO NOTHING;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created_trial_profile ON auth.users;
CREATE TRIGGER on_auth_user_created_trial_profile
AFTER INSERT ON auth.users
FOR EACH ROW EXECUTE FUNCTION public.create_trial_profile();

CREATE OR REPLACE FUNCTION public.consume_scan(p_user_id UUID, p_analysis_id TEXT)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_used INTEGER;
    v_limit INTEGER;
    v_remaining INTEGER;
BEGIN
    SELECT scans_used, scans_limit
      INTO v_used, v_limit
      FROM public.users
     WHERE id = p_user_id
     FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'user_not_found';
    END IF;

    IF EXISTS (
        SELECT 1 FROM public.scan_consumptions
         WHERE user_id = p_user_id AND analysis_id = p_analysis_id
    ) THEN
        RETURN jsonb_build_object(
            'blocked', false, 'duplicate', true,
            'scans_used', v_used, 'scans_limit', v_limit,
            'remaining', GREATEST(v_limit - v_used, 0)
        );
    END IF;

    IF COALESCE(v_used, 0) >= COALESCE(v_limit, 15) THEN
        RETURN jsonb_build_object(
            'blocked', true, 'duplicate', false,
            'scans_used', COALESCE(v_used, 0),
            'scans_limit', COALESCE(v_limit, 15), 'remaining', 0
        );
    END IF;

    UPDATE public.users
       SET scans_used = COALESCE(v_used, 0) + 1
     WHERE id = p_user_id;
    INSERT INTO public.scan_consumptions (user_id, analysis_id)
    VALUES (p_user_id, p_analysis_id);

    v_remaining := GREATEST(COALESCE(v_limit, 15) - COALESCE(v_used, 0) - 1, 0);
    RETURN jsonb_build_object(
        'blocked', false, 'duplicate', false,
        'scans_used', COALESCE(v_used, 0) + 1,
        'scans_limit', COALESCE(v_limit, 15), 'remaining', v_remaining
    );
END;
$$;

CREATE OR REPLACE FUNCTION public.approve_payment_request(p_payment_id UUID)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_payment public.payment_requests%ROWTYPE;
    v_credits INTEGER;
    v_price INTEGER;
    v_plan TEXT;
BEGIN
    SELECT * INTO v_payment
      FROM public.payment_requests
     WHERE id = p_payment_id
     FOR UPDATE;

    IF NOT FOUND OR lower(COALESCE(v_payment.status, '')) <> 'pending' THEN
        RAISE EXCEPTION 'pending_payment_not_found';
    END IF;

    v_plan := lower(COALESCE(v_payment.plan_id, ''));
    SELECT credits, price INTO v_credits, v_price
      FROM (VALUES
        ('starter_pack', 50, 900),
        ('standard_pack', 150, 2250),
        ('business_pro', 400, 4800),
        ('clearing_agency', 1000, 10500),
        ('annual_corporate', 3000, 28500),
        ('annual_enterprise', 6000, 54000)
      ) AS plans(plan_id, credits, price)
     WHERE plan_id = v_plan;

    IF v_credits IS NULL OR v_payment.amount_pkr IS DISTINCT FROM v_price THEN
        RAISE EXCEPTION 'invalid_plan_or_price';
    END IF;
    IF v_payment.user_id IS NULL THEN
        RAISE EXCEPTION 'payment_user_missing';
    END IF;

    UPDATE public.users
       SET plan = v_plan, scans_used = 0, scans_limit = v_credits,
           subscription_end_date = NULL, status = 'Active'
     WHERE id = v_payment.user_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'payment_user_not_found';
    END IF;

    UPDATE public.payment_requests
       SET status = 'approved', reviewed_at = now()
     WHERE id = p_payment_id;

    INSERT INTO public.notifications (user_id, kind, title, body, link)
    VALUES (v_payment.user_id, 'approval', 'Package approved',
            format('Your %s plan is active with %s scan credits.', v_plan, v_credits),
            '/dashboard/billing');

    RETURN jsonb_build_object('ok', true, 'plan_id', v_plan, 'credits', v_credits);
END;
$$;

REVOKE ALL ON FUNCTION public.consume_scan(UUID, TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.consume_scan(UUID, TEXT) TO service_role;
REVOKE ALL ON FUNCTION public.approve_payment_request(UUID) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.approve_payment_request(UUID) TO service_role;
