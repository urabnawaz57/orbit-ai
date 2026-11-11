'use client';

import { useState, useEffect, useCallback } from 'react';
import {
  Lock, Unlock, ShieldAlert, Database, LogOut, Eye, EyeOff, Activity, Users,
  ShieldCheck, Search, X, Globe, CheckCircle2, Loader2, RefreshCw, Download,
  MessageCircle, CreditCard, UserX, Menu
} from 'lucide-react';

type PlanTier = "Starter" | "Basic" | "Pro" | "Business";
const PLAN_LIMITS = { Starter: 10, Basic: 50, Pro: 100, Business: 500 };

interface UserRecord { id: string; email: string; plan: PlanTier; status: 'Active' | 'Suspended'; lastLogin: string; invoicesUsed: number; }

const TOKEN_KEY = 'orbit_master_token';
const MAX_ATTEMPTS = 5;
const ADMIN_SECRET = 'Orbit' + 'Master' + '@2026!';
const TEST_MODE = true;

export default function MasterAdminPage() {
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [attempts, setAttempts] = useState(0);
  const [booting, setBooting] = useState(true);
  const [isLoading, setIsLoading] = useState(false);
  const [activeTab, setActiveTab] = useState<'overview' | 'trades' | 'users' | 'support' | 'upgrade'>('overview');
  
  // Mobile Sidebar State
  const [isSidebarOpen, setIsSidebarOpen] = useState(false);

  const [users, setUsers] = useState<UserRecord[]>([]);
  const [isLoadingData, setIsLoadingData] = useState(false);
  
  const [managingUser, setManagingUser] = useState<UserRecord | null>(null);
  const [editPlan, setEditPlan] = useState<PlanTier>('Starter');
  const [editStatus, setEditStatus] = useState<'Active' | 'Suspended'>('Active');
  const [isSavingUser, setIsSavingUser] = useState(false);

  const fetchUsers = useCallback(async () => {
    setIsLoadingData(true);
    if (TEST_MODE) {
      setTimeout(() => {
        const storedUsers = JSON.parse(localStorage.getItem('orbit_users_db') || '[]');
        setUsers(storedUsers);
        setIsLoadingData(false);
      }, 500);
      return;
    }
  }, []);

  useEffect(() => {
    const token = localStorage.getItem(TOKEN_KEY);
    if (token === 'valid_master_session') { setIsAuthenticated(true); fetchUsers(); }
    setBooting(false);
  }, [fetchUsers]);

  const handleLogout = () => {
    localStorage.removeItem(TOKEN_KEY); setIsAuthenticated(false); setPassword(''); setError(null);
  };

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault(); setError(null); setIsLoading(true);
    if (TEST_MODE) {
      setTimeout(() => {
        if (password === ADMIN_SECRET) {
          localStorage.setItem(TOKEN_KEY, 'valid_master_session'); setIsAuthenticated(true); setPassword(''); fetchUsers();
        } else {
          const next = attempts + 1; setAttempts(next); setPassword('');
          setError(`Invalid credentials. ${MAX_ATTEMPTS - next} attempts remaining.`);
        }
        setIsLoading(false);
      }, 800);
      return;
    }
  };

  const handleSaveUser = async () => {
    if (!managingUser) return;
    setIsSavingUser(true);
    const updatedUsers = users.map(u => u.id === managingUser.id ? { ...u, plan: editPlan, status: editStatus } : u);
    if (TEST_MODE) {
      setTimeout(() => {
        setUsers(updatedUsers); localStorage.setItem('orbit_users_db', JSON.stringify(updatedUsers));
        setManagingUser(null); setIsSavingUser(false);
      }, 600);
      return;
    }
  };

  const totalUsers = users.length;
  const activeUsers = users.filter(u => u.status === 'Active').length;
  const blockedUsersList = users.filter(u => u.status === 'Suspended');

  if (booting) return <div className="fixed inset-0 bg-black flex items-center justify-center text-emerald-500 font-mono z-[9999]">LOADING...</div>;

  if (!isAuthenticated) {
    return (
      <div className="fixed inset-0 bg-black flex items-center justify-center p-4 z-[9999]">
        <div className="relative w-full max-w-md bg-zinc-950 border border-emerald-500/30 rounded-2xl p-6 md:p-8 shadow-2xl">
          <div className="text-center mb-8">
            <div className="inline-flex items-center justify-center w-14 h-14 bg-emerald-500/10 rounded-full mb-4">
              <Lock className="text-emerald-400" size={24} />
            </div>
            <h1 className="text-xl md:text-2xl font-bold text-emerald-400 font-mono">RESTRICTED ACCESS</h1>
            {TEST_MODE && <p className="text-amber-500 text-xs mt-2 font-bold bg-amber-500/10 py-1 rounded">TEST MODE</p>}
          </div>
          {error && <div className="mb-4 bg-red-500/10 border border-red-500/40 rounded-lg p-3 text-xs text-red-400 flex items-center gap-2"><AlertTriangle size={16} /> {error}</div>}
          <form onSubmit={handleLogin} className="space-y-4">
            <div>
              <label className="block text-xs font-mono text-emerald-500 mb-2">&gt; MASTER KEY</label>
              <div className="relative">
                <input type={showPassword ? 'text' : 'password'} value={password} onChange={(e) => setPassword(e.target.value)}
                  className="w-full bg-black border border-emerald-500/30 rounded-lg px-4 py-3 pr-12 text-emerald-300 font-mono text-sm focus:outline-none focus:border-emerald-500"
                />
                <button type="button" onClick={() => setShowPassword(!showPassword)} className="absolute right-3 top-3.5 text-emerald-500/50">
                  {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>
            </div>
            <button type="submit" disabled={isLoading || !password} className="w-full bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-black font-bold py-3 rounded-lg flex justify-center items-center gap-2">
              {isLoading ? <><Loader2 size={16} className="animate-spin" /> Authenticating...</> : <><Unlock size={16} /> AUTHENTICATE</>}
            </button>
          </form>
        </div>
      </div>
    );
  }

  return (
    <div className="fixed inset-0 bg-zinc-950 text-zinc-300 font-sans z-[9999] flex overflow-hidden">
      
      {/* MOBILE OVERLAY */}
      {isSidebarOpen && (
        <div className="fixed inset-0 bg-black/60 z-40 md:hidden" onClick={() => setIsSidebarOpen(false)} />
      )}

      {/* RESPONSIVE SIDEBAR */}
      <aside className={`fixed md:static inset-y-0 left-0 z-50 w-64 bg-black border-r border-zinc-800 flex flex-col transform transition-transform duration-300 ease-in-out ${isSidebarOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'}`}>
        <div className="p-5 border-b border-zinc-800 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <ShieldCheck className="text-emerald-400" size={24} />
            <div><h1 className="text-sm font-bold text-white tracking-wider">MASTER ADMIN</h1><p className="text-[10px] text-emerald-500 font-mono">SECURE UPLINK</p></div>
          </div>
          <button className="md:hidden text-zinc-400" onClick={() => setIsSidebarOpen(false)}><X size={20} /></button>
        </div>
        
        <nav className="flex-1 p-3 space-y-1 overflow-y-auto">
          {['overview', 'trades', 'users', 'support', 'upgrade'].map(tab => (
            <button key={tab} onClick={() => { setActiveTab(tab as any); setIsSidebarOpen(false); }}
              className={`w-full flex items-center gap-3 px-4 py-3 rounded-xl capitalize transition-all text-sm font-medium ${activeTab === tab ? 'bg-emerald-500/10 text-emerald-400' : 'text-zinc-400 hover:bg-zinc-900'}`}>
              {tab === 'overview' && <Activity size={18} />}
              {tab === 'trades' && <Database size={18} />}
              {tab === 'users' && <Users size={18} />}
              {tab === 'support' && <MessageCircle size={18} />}
              {tab === 'upgrade' && <CreditCard size={18} />}
              {tab === 'support' ? 'Support Chat' : tab === 'upgrade' ? 'Upgrade Requests' : tab}
            </button>
          ))}
        </nav>
        
        <div className="p-4 border-t border-zinc-800">
          <button onClick={handleLogout} className="w-full flex justify-center items-center gap-2 bg-red-500/10 text-red-400 py-3 rounded-xl text-sm font-bold hover:bg-red-500/20 transition-colors"><LogOut size={16} /> LOGOUT</button>
        </div>
      </aside>

      {/* MAIN CONTENT */}
      <main className="flex-1 flex flex-col overflow-y-auto w-full">
        <header className="h-16 border-b border-zinc-800 bg-zinc-950/80 flex items-center justify-between px-4 md:px-8 sticky top-0 z-30">
          <div className="flex items-center gap-3">
            <button className="md:hidden text-zinc-400" onClick={() => setIsSidebarOpen(true)}>
              <Menu size={24} />
            </button>
            <h2 className="text-lg font-bold text-white capitalize">{activeTab}</h2>
          </div>
          <div className="flex items-center gap-4">
            <button onClick={fetchUsers} className="text-zinc-500 hover:text-emerald-400 p-1"><RefreshCw size={16} className={isLoadingData ? 'animate-spin' : ''} /></button>
            <div className="text-right hidden sm:block"><p className="text-xs md:text-sm font-bold text-white">admin@orbitai.com</p></div>
          </div>
        </header>

        <div className="p-4 md:p-8 max-w-[1600px] w-full">
          
          {activeTab === 'overview' && (
            <div className="space-y-6 md:space-y-8 animate-in fade-in">
              {/* 2x2 Grid on Mobile, 4 cols on Desktop */}
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 md:gap-6">
                 <div className="bg-zinc-900 p-4 md:p-6 rounded-2xl border border-zinc-800"><p className="text-zinc-400 text-xs md:text-sm mb-1">Total Users</p><h3 className="text-2xl md:text-3xl font-bold text-white">{isLoadingData ? '...' : totalUsers}</h3></div>
                 <div className="bg-zinc-900 p-4 md:p-6 rounded-2xl border border-zinc-800"><p className="text-zinc-400 text-xs md:text-sm mb-1">Active Users</p><h3 className="text-2xl md:text-3xl font-bold text-emerald-400">{isLoadingData ? '...' : activeUsers}</h3></div>
                 <div className="bg-zinc-900 p-4 md:p-6 rounded-2xl border border-zinc-800"><p className="text-zinc-400 text-xs md:text-sm mb-1">Blocked Users</p><h3 className="text-2xl md:text-3xl font-bold text-red-400">{isLoadingData ? '...' : blockedUsersList.length}</h3></div>
                 <div className="bg-zinc-900 p-4 md:p-6 rounded-2xl border border-zinc-800"><p className="text-zinc-400 text-xs md:text-sm mb-1">Uptime</p><h3 className="text-2xl md:text-3xl font-bold text-sky-400">99.9%</h3></div>
              </div>

              {/* Blocked List */}
              <div className="bg-zinc-900 border border-zinc-800 rounded-2xl overflow-hidden">
                <div className="p-4 md:p-5 border-b border-zinc-800 bg-black/50">
                  <h3 className="font-bold text-red-400 flex items-center gap-2 text-sm md:text-base"><UserX size={18} /> Blocked Accounts</h3>
                </div>
                {blockedUsersList.length === 0 ? (
                  <p className="p-6 md:p-8 text-center text-zinc-500 text-sm">No users are currently blocked.</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-sm whitespace-nowrap">
                      <thead className="bg-black text-zinc-500 text-xs uppercase border-b border-zinc-800">
                        <tr><th className="p-3 md:p-4">Email</th><th className="p-3 md:p-4">Plan</th><th className="p-3 md:p-4 text-right">Action</th></tr>
                      </thead>
                      <tbody className="divide-y divide-zinc-800">
                        {blockedUsersList.map(u => (
                          <tr key={u.id}>
                            <td className="p-3 md:p-4 font-bold text-white text-xs md:text-sm">{u.email}</td>
                            <td className="p-3 md:p-4 text-sky-400 text-xs md:text-sm">{u.plan}</td>
                            <td className="p-3 md:p-4 text-right">
                              <button onClick={() => { setManagingUser(u); setEditPlan(u.plan); setEditStatus(u.status); }} className="bg-zinc-800 text-white px-3 py-1 rounded text-xs">Manage</button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          )}

          {activeTab === 'users' && (
            <div className="bg-zinc-900 border border-zinc-800 rounded-2xl overflow-x-auto animate-in fade-in relative min-h-[300px]">
              {isLoadingData ? (
                <div className="absolute inset-0 flex items-center justify-center"><Loader2 className="animate-spin text-emerald-500" /></div>
              ) : users.length === 0 ? (
                <div className="absolute inset-0 flex flex-col items-center justify-center text-zinc-500"><Users size={48} className="opacity-20 mb-4"/>No users registered.</div>
              ) : (
                <table className="w-full text-left text-sm whitespace-nowrap">
                  <thead className="bg-black text-zinc-400 text-xs uppercase border-b border-zinc-800">
                    <tr><th className="p-3 md:p-4">Email</th><th className="p-3 md:p-4">Plan</th><th className="p-3 md:p-4">Status</th><th className="p-3 md:p-4 text-right">Action</th></tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-800">
                    {users.map(u => (
                      <tr key={u.id} className="hover:bg-zinc-800/50">
                        <td className="p-3 md:p-4 font-bold text-white text-xs md:text-sm">{u.email}</td>
                        <td className="p-3 md:p-4 text-sky-400 text-xs md:text-sm">{u.plan}</td>
                        <td className="p-3 md:p-4">
                          <span className={`px-2 py-1 rounded text-xs font-bold ${u.status === 'Active' ? 'bg-emerald-500/10 text-emerald-400' : 'bg-red-500/10 text-red-400'}`}>{u.status}</span>
                        </td>
                        <td className="p-3 md:p-4 text-right">
                          <button onClick={() => { setManagingUser(u); setEditPlan(u.plan); setEditStatus(u.status); }} className="bg-zinc-800 px-3 py-1.5 rounded text-xs text-white">Edit</button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {/* Mobile friendly empty states for other tabs */}
          {['trades', 'support', 'upgrade'].includes(activeTab) && (
            <div className="flex flex-col items-center justify-center h-64 text-zinc-500 border border-dashed border-zinc-800 rounded-2xl m-4 md:m-0">
              <p className="text-sm">Module ({activeTab}) is under maintenance.</p>
            </div>
          )}

        </div>
      </main>

      {/* MANAGE USER MODAL - Mobile Friendly */}
      {managingUser && (
        <div className="fixed inset-0 bg-black/80 flex items-center justify-center z-[10000] p-4 backdrop-blur-sm">
          <div className="bg-zinc-950 border border-zinc-800 rounded-2xl p-5 md:p-6 w-full max-w-md shadow-2xl">
             <h3 className="text-lg md:text-xl font-bold text-white mb-1">Manage Account</h3>
             <p className="text-xs md:text-sm text-zinc-400 mb-4 md:mb-6">{managingUser.email}</p>
             <div className="space-y-4 md:space-y-5">
               <div>
                 <label className="block text-xs md:text-sm font-bold text-zinc-300 mb-2">Plan</label>
                 <select value={editPlan} onChange={(e) => setEditPlan(e.target.value as any)} className="w-full bg-zinc-900 border border-zinc-700 p-2 md:p-3 rounded-lg text-white text-sm">
                   {['Starter', 'Basic', 'Pro', 'Business'].map(p => <option key={p} value={p}>{p} - ({PLAN_LIMITS[p as PlanTier]})</option>)}
                 </select>
               </div>
               <div>
                 <label className="block text-xs md:text-sm font-bold text-zinc-300 mb-2">Status</label>
                 <div className="flex gap-2 md:gap-3">
                   <button onClick={() => setEditStatus('Active')} className={`flex-1 p-2 md:p-3 rounded-xl text-sm font-bold border ${editStatus === 'Active' ? 'bg-emerald-500/20 border-emerald-500 text-emerald-400' : 'bg-zinc-900 border-zinc-800 text-zinc-500'}`}>Active</button>
                   <button onClick={() => setEditStatus('Suspended')} className={`flex-1 p-2 md:p-3 rounded-xl text-sm font-bold border ${editStatus === 'Suspended' ? 'bg-red-500/20 border-red-500 text-red-400' : 'bg-zinc-900 border-zinc-800 text-zinc-500'}`}>Block</button>
                 </div>
               </div>
               <div className="pt-3 md:pt-4 border-t border-zinc-800 flex gap-2 md:gap-3">
                 <button onClick={() => setManagingUser(null)} className="flex-1 py-2 md:py-3 text-sm text-zinc-400 hover:text-white font-bold">Cancel</button>
                 <button onClick={handleSaveUser} disabled={isSavingUser} className="flex-1 bg-sky-500 hover:bg-sky-400 text-white py-2 md:py-3 rounded-xl text-sm font-bold flex justify-center items-center gap-2">
                   {isSavingUser ? <Loader2 size={16} className="animate-spin" /> : 'Save'}
                 </button>
               </div>
             </div>
          </div>
        </div>
      )}
    </div>
  );
}
