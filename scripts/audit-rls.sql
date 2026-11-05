-- File: scripts/audit-rls.sql
-- Purpose: Verify RLS is enabled on all tables and check policies

-- 1. Tables WITHOUT RLS (should be empty or only system tables)
SELECT schemaname, tablename
FROM pg_tables
WHERE schemaname = 'public' AND rowsecurity = FALSE
ORDER BY tablename;

-- 2. Tables with RLS — count policies
SELECT t.tablename, COUNT(p.policyname) AS policy_count
FROM pg_tables t
LEFT JOIN pg_policies p ON p.tablename = t.tablename AND p.schemaname = 'public'
WHERE t.schemaname = 'public'
GROUP BY t.tablename
ORDER BY t.tablename;

-- 3. All policies
SELECT schemaname, tablename, policyname, cmd, roles
FROM pg_policies
WHERE schemaname = 'public'
ORDER BY tablename, policyname;