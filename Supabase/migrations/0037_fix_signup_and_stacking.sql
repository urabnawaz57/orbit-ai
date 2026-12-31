ALTER TABLE public.users
    ADD COLUMN IF NOT EXISTS email TEXT,
    ADD COLUMN IF NOT EXISTS full_name TEXT,
    ADD COLUMN IF NOT EXISTS company_name TEXT,
    ADD COLUMN IF NOT EXISTS plan TEXT NOT NULL DEFAULT 'Free Trial',
    ADD COLUMN IF NOT EXISTS scans_used INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS scans_limit INTEGER NOT NULL DEFAULT 15;

ALTER TABLE public.payment_requests
    ADD COLUMN IF NOT EXISTS credits_to_add INTEGER,
    ADD COLUMN IF NOT EXISTS credits INTEGER;

UPDATE public.payment_requests
   SET credits_to_add = COALESCE(credits_to_add, credits),
       credits = COALESCE(credits, credits_to_add)
 WHERE credits_to_add IS NULL OR credits IS NULL;

ALTER TABLE public.payment_requests
    ALTER COLUMN amount_pkr TYPE NUMERIC(12, 2)
    USING amount_pkr::NUMERIC(12, 2);

WITH ranked_pending AS (
    SELECT id, row_number() OVER (PARTITION BY user_id ORDER BY created_at DESC, id DESC) AS position
      FROM public.payment_requests
     WHERE status = 'pending'
)
UPDATE public.payment_requests AS payment
   SET status = 'rejected',
       admin_note = COALESCE(NULLIF(payment.admin_note, ''), 'Closed when consolidating duplicate pending requests.')
  FROM ranked_pending AS ranked
 WHERE payment.id = ranked.id AND ranked.position > 1;

CREATE UNIQUE INDEX IF NOT EXISTS payment_requests_one_pending_per_user
    ON public.payment_requests (user_id)
    WHERE status = 'pending';

CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_name TEXT;
    v_company TEXT;
BEGIN
    v_name := COALESCE(
        NULLIF(NEW.raw_user_meta_data->>'full_name', ''),
        NULLIF(NEW.raw_user_meta_data->>'name', ''),
        NULLIF(split_part(COALESCE(NEW.email, ''), '@', 1), ''),
        'Account'
    );
    v_company := COALESCE(NEW.raw_user_meta_data->>'company_name', '');

    INSERT INTO public.users
        (id, email, full_name, company_name, plan, scans_used, scans_limit)
    VALUES
        (NEW.id, COALESCE(NEW.email, NULLIF(NEW.raw_user_meta_data->>'email', ''), ''),
        v_name, v_company, 'Free Trial', 0, 15)
    ON CONFLICT (id) DO UPDATE SET
        email = EXCLUDED.email,
        full_name = CASE
            WHEN NULLIF(EXCLUDED.full_name, '') IS NOT NULL THEN EXCLUDED.full_name
            ELSE public.users.full_name
        END,
        company_name = CASE
            WHEN NULLIF(EXCLUDED.company_name, '') IS NOT NULL THEN EXCLUDED.company_name
            ELSE public.users.company_name
        END;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created_trial_profile ON auth.users;
DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
AFTER INSERT ON auth.users
FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();

CREATE OR REPLACE FUNCTION public.sync_user_profile(
    p_user_id UUID, p_email TEXT, p_full_name TEXT, p_company_name TEXT
)
RETURNS SETOF public.users
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
    RETURN QUERY
    INSERT INTO public.users (id, email, full_name, company_name, plan, scans_used, scans_limit)
    VALUES (
        p_user_id, p_email, COALESCE(NULLIF(p_full_name, ''), split_part(p_email, '@', 1)),
        COALESCE(p_company_name, ''), 'Free Trial', 0, 15
    )
    ON CONFLICT (id) DO UPDATE SET
        email = EXCLUDED.email,
        full_name = CASE WHEN EXCLUDED.full_name <> '' THEN EXCLUDED.full_name ELSE public.users.full_name END,
        company_name = CASE WHEN EXCLUDED.company_name <> '' THEN EXCLUDED.company_name ELSE public.users.company_name END
    RETURNING *;
END;
$$;

CREATE OR REPLACE FUNCTION public.approve_payment_request(p_payment_id UUID)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_payment public.payment_requests%ROWTYPE;
    v_credits INTEGER;
    v_expected NUMERIC(12, 2);
    v_plan TEXT;
    v_new_limit INTEGER;
BEGIN
    SELECT * INTO v_payment
      FROM public.payment_requests
     WHERE id = p_payment_id
     FOR UPDATE;

    IF NOT FOUND OR lower(COALESCE(v_payment.status, '')) <> 'pending' THEN
        RAISE EXCEPTION 'pending_payment_not_found';
    END IF;

    v_plan := lower(COALESCE(v_payment.plan_id, ''));
    CASE v_plan
        WHEN 'starter_pack' THEN
            v_credits := 200;
            v_expected := 2999;
        WHEN 'growth_pack' THEN
            v_credits := 500;
            v_expected := 6499;
        WHEN 'business_pro' THEN
            v_credits := 1000;
            v_expected := 11999;
        WHEN 'custom_enterprise' THEN
            v_credits := COALESCE(v_payment.credits_to_add, v_payment.credits);
            IF v_credits BETWEEN 1001 AND 2000 THEN
                v_expected := v_credits * 11;
            ELSIF v_credits BETWEEN 2001 AND 10000 THEN
                v_expected := v_credits * 10.5;
            ELSE
                RAISE EXCEPTION 'invalid_credit_quantity';
            END IF;
        ELSE
            RAISE EXCEPTION 'invalid_plan';
    END CASE;

    IF v_payment.amount_pkr IS DISTINCT FROM v_expected THEN
        RAISE EXCEPTION 'invalid_plan_or_price';
    END IF;
    IF v_payment.credits_to_add IS NOT NULL
       AND v_payment.credits IS NOT NULL
       AND v_payment.credits_to_add <> v_payment.credits THEN
        RAISE EXCEPTION 'payment_credit_columns_mismatch';
    END IF;
    IF COALESCE(v_payment.credits_to_add, v_payment.credits) IS NOT NULL
       AND COALESCE(v_payment.credits_to_add, v_payment.credits) <> v_credits THEN
        RAISE EXCEPTION 'invalid_credit_quantity';
    END IF;

    UPDATE public.users
       SET plan = v_plan,
           scans_limit = COALESCE(scans_limit, 0) + v_credits,
           status = 'Active'
     WHERE id = v_payment.user_id
     RETURNING scans_limit INTO v_new_limit;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'payment_user_not_found';
    END IF;

    UPDATE public.payment_requests
       SET status = 'approved', reviewed_at = now()
     WHERE id = p_payment_id AND status = 'pending';

    IF NOT FOUND THEN
        RAISE EXCEPTION 'pending_payment_not_found';
    END IF;

    INSERT INTO public.notifications (user_id, kind, title, body, link)
    VALUES (v_payment.user_id, 'approval', 'Payment approved',
            format('%s credits have been added to your balance. Your credits never expire.', v_credits),
            '/dashboard/billing');

    RETURN jsonb_build_object(
        'ok', true, 'plan_id', v_plan, 'credits', v_credits,
        'scans_limit', v_new_limit, 'user_id', v_payment.user_id
    );
END;
$$;

REVOKE ALL ON FUNCTION public.handle_new_user() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.sync_user_profile(UUID, TEXT, TEXT, TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.sync_user_profile(UUID, TEXT, TEXT, TEXT) TO service_role;
REVOKE ALL ON FUNCTION public.approve_payment_request(UUID) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.approve_payment_request(UUID) TO service_role;
