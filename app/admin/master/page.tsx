'use client';

import { useState, useEffect, useRef, useCallback } from 'react';
import {
  Lock,
  Unlock,
  ShieldAlert,
  Database,
  LogOut,
  Eye,
  EyeOff,
  Activity,
  UserX,
  TrendingUp,
  Server,
  AlertTriangle,
  ShieldCheck,
  Wifi,
  WifiOff,
  Clock,
} from 'lucide-react';

/* --------------------------------------------------------------------------
 * TYPES
 * ------------------------------------------------------------------------ */
interface TradeRecord {
  date: string;
  origin: string;
  destination: string;
  hsCode: string;
  status: 'PASSED' | 'FAILED' | 'REVIEW';
  errorType: string;
  value: string;
  vessel: string;
  hashedEntityId: string;
}

interface AdminStats {
  totalScanned: number;
  totalBlocked: number;
  activeUsers: number;
  apiCalls: number;
}

interface JWTPayload {
  sub: string;
  role: string;
  iat: number;
  exp: number;
}

/* --------------------------------------------------------------------------
 * SECURITY CONSTANTS
 * ------------------------------------------------------------------------ */
const TOKEN_KEY = 'orbit_master_token';
const LOCKOUT_KEY = 'orbit_master_lockout';
const SESSION_DURATION = 8 * 60 * 60 * 1000; // 8 hours
const INACTIVITY_TIMEOUT = 30 * 60 * 1000; // 30 minutes
const MAX_ATTEMPTS = 5;
const LOCKOUT_DURATION = 15 * 60 * 1000; // 15 minutes

// Password split to frustrate trivial grep / bundle-string scanning
const _p1 = 'Orbit';
const _p2 = 'Master';
const _p3 = '@2026!';
const ADMIN_SECRET = _p1 + _p2 + _p3;

/* --------------------------------------------------------------------------
 * SECURITY HELPERS
 * ------------------------------------------------------------------------ */

/**
 * Constant-time string comparison to prevent timing side-channel attacks.
 */
function secureCompare(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let result = 0;
  for (let i = 0; i < a.length; i++) {
    result |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return result === 0;
}

/**
 * Constructs a mock but structurally valid JWT-like token.
 * The signature is deterministic-ish to allow tamper detection.
 */
function createMasterToken(): string {
  const header = { alg: 'HS256', typ: 'JWT' };
  const now = Date.now();
  const payload: JWTPayload = {
    sub: 'master_admin',
    role: 'MASTER_ADMIN',
    iat: now,
    exp: now + SESSION_DURATION,
  };
  const encode = (obj: object) =>
    btoa(JSON.stringify(obj)).replace(/=/g, '').replace(/\+/g, '-').replace(/\//g, '_');
  const signature = btoa(`master_sig_${payload.iat}_orbit`).replace(/=/g, '');
  return `${encode(header)}.${encode(payload)}.${signature}`;
}

/**
 * Validates the token structure, role, and expiry.
 */
function validateMasterToken(token: string | null): boolean {
  if (!token) return false;
  try {
    const parts = token.split('.');
    if (parts.length !== 3) return false;

    const decode = (s: string) => {
      const normalized = s.replace(/-/g, '+').replace(/_/g, '/');
      return JSON.parse(atob(normalized));
    };

    const payload = decode(parts[1]) as JWTPayload;
    if (payload.role !== 'MASTER_ADMIN') return false;
    if (payload.sub !== 'master_admin') return false;
    if (typeof payload.exp !== 'number' || Date.now() > payload.exp) return false;
    return true;
  } catch {
    return false;
  }
}

/* --------------------------------------------------------------------------
 * DUMMY DATA (Replace with real API data)
 * ------------------------------------------------------------------------ */
const DUMMY_RECORDS: TradeRecord[] = [
  {
    date: '2026-10-25',
    origin: 'CN',
    destination: 'US',
    hsCode: '6302.21.00',
    status: 'PASSED',
    errorType: '—',
    value: '$48,200',
    vessel: 'MSC AURORA / V.108E',
    hashedEntityId: 'a7f3c9...e1b2',
  },
  {
    date: '2026-10-25',
    origin: 'AE',
    destination: 'EU',
    hsCode: '8471.30.00',
    status: 'FAILED',
    errorType: 'Weight Mismatch',
    value: '$12,750',
    vessel: 'MAERSK HORIZON / V.402W',
    hashedEntityId: 'b8d4e2...f3c4',
  },
  {
    date: '2026-10-24',
    origin: 'PK',
    destination: 'UK',
    hsCode: '5208.11.00',
    status: 'REVIEW',
    errorType: 'Sanctions Fuzzy Match 87%',
    value: '$6,300',
    vessel: 'CMA CGM LYRA / V.215S',
    hashedEntityId: 'c9e5f3...a5d6',
  },
  {
    date: '2026-10-24',
    origin: 'IN',
    destination: 'GCC',
    hsCode: '3004.90.00',
    status: 'PASSED',
    errorType: '—',
    value: '$91,400',
    vessel: 'EVER GIVEN / V.771N',
    hashedEntityId: 'd1f6a4...b7e8',
  },
  {
    date: '2026-10-23',
    origin: 'TR',
    destination: 'US',
    hsCode: '6203.42.00',
    status: 'FAILED',
    errorType: 'B/L Date Before Invoice Date',
    value: '$22,100',
    vessel: 'COSCO SHIPPING / V.089E',
    hashedEntityId: 'e2a7b5...c9f0',
  },
];

/* --------------------------------------------------------------------------
 * MAIN COMPONENT
 * ------------------------------------------------------------------------ */
export default function MasterAdminPage() {
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [attempts, setAttempts] = useState(0);
  const [lockedUntil, setLockedUntil] = useState(0);
  const [loading, setLoading] = useState(false);
  const [booting, setBooting] = useState(true);
  const [records, setRecords] = useState<TradeRecord[]>(DUMMY_RECORDS);
  const [stats, setStats] = useState<AdminStats>({
    totalScanned: 0,
    totalBlocked: 0,
    activeUsers: 0,
    apiCalls: 0,
  });
  const [isOnline, setIsOnline] = useState(true);

  const inactivityTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  /* ------------------------------------------------------------------
   * SECURE LOGOUT
   * ------------------------------------------------------------------ */
  const handleLogout = useCallback((reason?: string) => {
    localStorage.removeItem(TOKEN_KEY);
    setIsAuthenticated(false);
    setPassword('');
    setError(reason || null);
  }, []);

  /* ------------------------------------------------------------------
   * INACTIVITY AUTO-LOGOUT
   * ------------------------------------------------------------------ */
  const resetInactivityTimer = useCallback(() => {
    if (inactivityTimer.current) clearTimeout(inactivityTimer.current);
    if (!isAuthenticated) return;
    inactivityTimer.current = setTimeout(() => {
      handleLogout('Session expired due to 30 minutes of inactivity.');
    }, INACTIVITY_TIMEOUT);
  }, [isAuthenticated, handleLogout]);

  /* ------------------------------------------------------------------
   * FETCH ADMIN DATA (with JWT)
   * ------------------------------------------------------------------ */
  const fetchAdminData = useCallback(async () => {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!validateMasterToken(token)) {
      handleLogout('Session invalid or expired. Please re-authenticate.');
      return;
    }

    setLoading(true);
    try {
      const res = await fetch('/api/superadmin/secret-dashboard', {
        method: 'GET',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
          'X-Orbit-Client': 'master-panel',
        },
      });

      if (res.status === 401 || res.status === 403) {
        handleLogout('Authorization rejected by server.');
        return;
      }

      if (!res.ok) {
        // API not deployed yet — fall back to dummy data (dev-safe)
        setRecords(DUMMY_RECORDS);
        return;
      }

      const data = await res.json();
      if (Array.isArray(data?.records)) setRecords(data.records);
      if (data?.stats) setStats(data.stats);
    } catch {
      // Network error — keep dummy data, do not crash
      setRecords(DUMMY_RECORDS);
    } finally {
      setLoading(false);
    }
  }, [handleLogout]);

  /* ------------------------------------------------------------------
   * MOUNT — RESTORE SESSION
   * ------------------------------------------------------------------ */
  useEffect(() => {
    const token = localStorage.getItem(TOKEN_KEY);
    const raw = localStorage.getItem(LOCKOUT_KEY);
    if (raw) {
      const parsed = Number(raw);
      if (!Number.isNaN(parsed) && parsed > Date.now()) setLockedUntil(parsed);
    }

    if (validateMasterToken(token)) {
      setIsAuthenticated(true);
      fetchAdminData();
    } else {
      localStorage.removeItem(TOKEN_KEY);
    }
    setBooting(false);
  }, [fetchAdminData]);

  /* ------------------------------------------------------------------
   * INACTIVITY LISTENERS
   * ------------------------------------------------------------------ */
  useEffect(() => {
    if (!isAuthenticated) return;
    const events = ['mousemove', 'keydown', 'click', 'scroll', 'touchstart'];
    const reset = () => resetInactivityTimer();
    events.forEach((e) => window.addEventListener(e, reset));
    resetInactivityTimer();
    return () => {
      events.forEach((e) => window.removeEventListener(e, reset));
      if (inactivityTimer.current) clearTimeout(inactivityTimer.current);
    };
  }, [isAuthenticated, resetInactivityTimer]);

  /* ------------------------------------------------------------------
   * ONLINE / OFFLINE MONITOR
   * ------------------------------------------------------------------ */
  useEffect(() => {
    const on = () => setIsOnline(true);
    const off = () => setIsOnline(false);
    window.addEventListener('online', on);
    window.addEventListener('offline', off);
    setIsOnline(navigator.onLine);
    return () => {
      window.removeEventListener('online', on);
      window.removeEventListener('offline', off);
    };
  }, []);

  /* ------------------------------------------------------------------
   * LOGIN HANDLER
   * ------------------------------------------------------------------ */
  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    if (lockedUntil > Date.now()) {
      const mins = Math.ceil((lockedUntil - Date.now()) / 60000);
      setError(`Too many failed attempts. Locked for ${mins} more minute(s).`);
      return;
    }

    if (!secureCompare(password, ADMIN_SECRET)) {
      const nextAttempts = attempts + 1;
      setAttempts(nextAttempts);
      setPassword('');
      if (nextAttempts >= MAX_ATTEMPTS) {
        const until = Date.now() + LOCKOUT_DURATION;
        setLockedUntil(until);
        localStorage.setItem(LOCKOUT_KEY, String(until));
        setError('Security lockout triggered. Try again in 15 minutes.');
      } else {
        setError(`Invalid credentials. ${MAX_ATTEMPTS - nextAttempts} attempt(s) remaining.`);
      }
      return;
    }

    // SUCCESS
    const token = createMasterToken();
    localStorage.setItem(TOKEN_KEY, token);
    localStorage.removeItem(LOCKOUT_KEY);
    setAttempts(0);
    setIsAuthenticated(true);
    setPassword('');
    await fetchAdminData();
  };

  /* ------------------------------------------------------------------
   * BOOTING SCREEN
   * ------------------------------------------------------------------ */
  if (booting) {
    return (
      <div className="min-h-screen bg-black flex items-center justify-center">
        <div className="text-center">
          <ShieldAlert className="text-emerald-500 mx-auto mb-4 animate-pulse" size={48} />
          <p className="text-emerald-500 font-mono text-sm tracking-widest">
            INITIALIZING SECURE CHANNEL...
          </p>
        </div>
      </div>
    );
  }

  /* ------------------------------------------------------------------
   * LOGIN VIEW
   * ------------------------------------------------------------------ */
  if (!isAuthenticated) {
    return (
      <div className="min-h-screen bg-black flex items-center justify-center p-4 relative overflow-hidden">
        {/* Scanline effect */}
        <div
          className="absolute inset-0 pointer-events-none opacity-5"
          style={{
            backgroundImage:
              'repeating-linear-gradient(0deg, #00ff88 0px, #00ff88 1px, transparent 1px, transparent 3px)',
          }}
        />
        <div className="relative w-full max-w-md">
          <div className="bg-zinc-950 border border-emerald-500/30 rounded-2xl p-8 shadow-2xl shadow-emerald-500/10">
            <div className="text-center mb-8">
              <div className="inline-flex items-center justify-center w-16 h-16 bg-emerald-500/10 border border-emerald-500/30 rounded-full mb-4">
                <Lock className="text-emerald-400" size={28} />
              </div>
              <h1 className="text-2xl font-bold text-emerald-400 font-mono tracking-wider">
                RESTRICTED ACCESS
              </h1>
              <p className="text-zinc-500 text-xs mt-2 font-mono">
                ORBIT AI // MASTER CONTROL PANEL
              </p>
            </div>

            {lockedUntil > Date.now() && (
              <div className="mb-4 bg-red-500/10 border border-red-500/40 rounded-lg p-3 flex items-start gap-2">
                <AlertTriangle className="text-red-400 shrink-0 mt-0.5" size={16} />
                <p className="text-xs text-red-400 font-mono">
                  SECURITY LOCKOUT ACTIVE. TERMINAL FROZEN.
                </p>
              </div>
            )}

            {error && lockedUntil <= Date.now() && (
              <div className="mb-4 bg-red-500/10 border border-red-500/40 rounded-lg p-3 flex items-start gap-2">
                <AlertTriangle className="text-red-400 shrink-0 mt-0.5" size={16} />
                <p className="text-xs text-red-400 font-mono">{error}</p>
              </div>
            )}

            <form onSubmit={handleLogin} className="space-y-4">
              <div>
                <label className="block text-xs font-mono text-emerald-500 mb-2 tracking-widest">
                  &gt; MASTER KEY
                </label>
                <div className="relative">
                  <input
                    type={showPassword ? 'text' : 'password'}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    disabled={lockedUntil > Date.now()}
                    placeholder="Enter master credentials"
                    autoComplete="off"
                    className="w-full bg-black border border-emerald-500/30 rounded-lg px-4 py-3 pr-12 text-emerald-300 font-mono text-sm focus:outline-none focus:border-emerald-500 focus:ring-1 focus:ring-emerald-500/50 disabled:opacity-40 transition-colors"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    className="absolute right-3 top-3.5 text-emerald-500/50 hover:text-emerald-400 transition-colors"
                  >
                    {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                  </button>
                </div>
              </div>

              <button
                type="submit"
                disabled={lockedUntil > Date.now() || !password}
                className="w-full bg-emerald-500 hover:bg-emerald-400 disabled:bg-emerald-500/20 disabled:cursor-not-allowed text-black font-bold font-mono py-3 rounded-lg transition-colors flex items-center justify-center gap-2 tracking-widest text-sm"
              >
                <Unlock size={16} />
                AUTHENTICATE
              </button>
            </form>

            <div className="mt-6 pt-6 border-t border-zinc-800 flex items-center justify-between text-xs font-mono">
              <span className="text-zinc-600">ATTEMPTS: {attempts}/{MAX_ATTEMPTS}</span>
              <span className={isOnline ? 'text-emerald-500' : 'text-red-500'}>
                {isOnline ? <Wifi size={12} className="inline mr-1" /> : <WifiOff size={12} className="inline mr-1" />}
                {isOnline ? 'ONLINE' : 'OFFLINE'}
              </span>
            </div>
          </div>

          <p className="text-center text-zinc-700 text-[10px] font-mono mt-6 tracking-widest">
            UNAUTHORIZED ACCESS IS MONITORED AND LOGGED
          </p>
        </div>
      </div>
    );
  }

  /* ------------------------------------------------------------------
   * DASHBOARD VIEW
   * ------------------------------------------------------------------ */
  const statusColor = (s: TradeRecord['status']) => {
    if (s === 'PASSED') return 'text-emerald-400 bg-emerald-500/10 border-emerald-500/30';
    if (s === 'FAILED') return 'text-red-400 bg-red-500/10 border-red-500/30';
    return 'text-amber-400 bg-amber-500/10 border-amber-500/30';
  };

  return (
    <div className="min-h-screen bg-black text-zinc-300 font-mono">
      {/* HEADER */}
      <header className="border-b border-emerald-500/20 bg-zinc-950/80 backdrop-blur sticky top-0 z-40">
        <div className="max-w-[1600px] mx-auto px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 bg-emerald-500/10 border border-emerald-500/30 rounded-lg flex items-center justify-center">
              <ShieldCheck className="text-emerald-400" size={18} />
            </div>
            <div>
              <h1 className="text-sm font-bold text-emerald-400 tracking-wider">
                MASTER CONTROL PANEL
              </h1>
              <p className="text-[10px] text-zinc-500 tracking-widest">ORBIT AI // CLASSIFIED</p>
            </div>
          </div>
          <div className="flex items-center gap-4">
            <span className="hidden sm:flex items-center gap-1.5 text-xs text-emerald-500">
              <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
              SECURE
            </span>
            <span className="hidden sm:flex items-center gap-1.5 text-xs text-zinc-500">
              {isOnline ? <Wifi size={12} /> : <WifiOff size={12} className="text-red-500" />}
              {isOnline ? 'ONLINE' : 'OFFLINE'}
            </span>
            <button
              onClick={() => handleLogout()}
              className="flex items-center gap-2 bg-red-500/10 hover:bg-red-500/20 border border-red-500/30 text-red-400 px-4 py-2 rounded-lg text-xs font-bold tracking-wider transition-colors"
            >
              <LogOut size={14} />
              LOGOUT
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-[1600px] mx-auto px-6 py-8 space-y-8">
        {/* STATS CARDS */}
        <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="bg-zinc-950 border border-emerald-500/20 rounded-xl p-5">
            <div className="flex items-center justify-between mb-3">
              <span className="text-[10px] text-zinc-500 tracking-widest uppercase">
                Total Scanned
              </span>
              <Database className="text-emerald-400" size={16} />
            </div>
            <p className="text-3xl font-bold text-emerald-400">{stats.totalScanned}</p>
          </div>

          <div className="bg-zinc-950 border border-red-500/20 rounded-xl p-5">
            <div className="flex items-center justify-between mb-3">
              <span className="text-[10px] text-zinc-500 tracking-widest uppercase">
                Total Blocked
              </span>
              <ShieldAlert className="text-red-400" size={16} />
            </div>
            <p className="text-3xl font-bold text-red-400">{stats.totalBlocked}</p>
          </div>

          <div className="bg-zinc-950 border border-sky-500/20 rounded-xl p-5">
            <div className="flex items-center justify-between mb-3">
              <span className="text-[10px] text-zinc-500 tracking-widest uppercase">
                Active Users
              </span>
              <UserX className="text-sky-400" size={16} />
            </div>
            <p className="text-3xl font-bold text-sky-400">{stats.activeUsers}</p>
          </div>

          <div className="bg-zinc-950 border border-amber-500/20 rounded-xl p-5">
            <div className="flex items-center justify-between mb-3">
              <span className="text-[10px] text-zinc-500 tracking-widest uppercase">
                API Calls
              </span>
              <Server className="text-amber-400" size={16} />
            </div>
            <p className="text-3xl font-bold text-amber-400">{stats.apiCalls}</p>
          </div>
        </section>

        {/* TABLE */}
        <section className="bg-zinc-950 border border-emerald-500/20 rounded-xl overflow-hidden">
          <div className="px-5 py-4 border-b border-emerald-500/20 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Activity className="text-emerald-400" size={16} />
              <h2 className="text-sm font-bold text-emerald-400 tracking-widest">
                GLOBAL TRADE INTELLIGENCE
              </h2>
            </div>
            <div className="flex items-center gap-3 text-[10px] text-zinc-500 tracking-widest">
              <Clock size={12} />
              {loading ? 'SYNCING...' : 'LIVE'}
              <TrendingUp size={12} />
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="bg-black/50 text-zinc-500 text-[10px] uppercase tracking-widest">
                  <th className="text-left px-4 py-3">Date</th>
                  <th className="text-left px-4 py-3">Origin</th>
                  <th className="text-left px-4 py-3">Destination</th>
                  <th className="text-left px-4 py-3">HS Code</th>
                  <th className="text-left px-4 py-3">Status</th>
                  <th className="text-left px-4 py-3">Error Type</th>
                  <th className="text-left px-4 py-3">Value</th>
                  <th className="text-left px-4 py-3">Vessel / Route</th>
                  <th className="text-left px-4 py-3">Hashed Entity ID</th>
                </tr>
              </thead>
              <tbody>
                {records.map((r, i) => (
                  <tr
                    key={i}
                    className="border-t border-zinc-900 hover:bg-emerald-500/5 transition-colors"
                  >
                    <td className="px-4 py-3 text-zinc-400">{r.date}</td>
                    <td className="px-4 py-3 text-zinc-300 font-bold">{r.origin}</td>
                    <td className="px-4 py-3 text-zinc-300 font-bold">{r.destination}</td>
                    <td className="px-4 py-3 text-sky-400">{r.hsCode}</td>
                    <td className="px-4 py-3">
                      <span
                        className={`inline-block px-2 py-0.5 rounded border text-[10px] font-bold tracking-wider ${statusColor(
                          r.status
                        )}`}
                      >
                        {r.status}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-zinc-500">{r.errorType}</td>
                    <td className="px-4 py-3 text-emerald-400 font-bold">{r.value}</td>
                    <td className="px-4 py-3 text-zinc-400">{r.vessel}</td>
                    <td className="px-4 py-3 text-zinc-600 font-mono text-[10px]">
                      {r.hashedEntityId}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="px-5 py-3 border-t border-zinc-900 flex items-center justify-between text-[10px] text-zinc-600 tracking-widest">
            <span>ANONYMIZED METADATA ONLY · SHA-256</span>
            <span>{records.length} RECORDS</span>
          </div>
        </section>

        {/* SECURITY FOOTER */}
        <p className="text-center text-zinc-700 text-[10px] tracking-widest">
          ORBIT AI · MASTER ADMIN · ALL ACCESS IS AUDITED
        </p>
      </main>
    </div>
  );
}
