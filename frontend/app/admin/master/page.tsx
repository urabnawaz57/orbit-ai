'use client';
import { useState, useEffect } from 'react';
import { Lock, Unlock, AlertTriangle, Activity, Database, Users, ShieldCheck, LogOut, Eye, EyeOff, , Menu, X, UserX, MessageCircle, CreditCard } from 'lucide-react';
import OrbitSpinner from '@/components/OrbitSpinner';

const TOKEN_KEY = 'orbit_master_token';
const ADMIN_SECRET = 'OrbitMaster@2026!';

export default function MasterAdminPage() {
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [booting, setBooting] = useState(true);
  const [isLoading, setIsLoading] = useState(false);
  const [activeTab, setActiveTab] = useState<'overview' | 'trades' | 'users' | 'support' | 'upgrade'>('overview');
  const [isSidebarOpen, setIsSidebarOpen] = useState(false);
  const [users, setUsers] = useState<any[]>([]);
  const [isLoadingData, setIsLoadingData] = useState(false);

  useEffect(() => {
    const token = localStorage.getItem(TOKEN_KEY);
    if (token === 'valid_master_session') { setIsAuthenticated(true); fetchUsers(); }
    setBooting(false);
  }, []);

  const fetchUsers = () => {
    setIsLoadingData(true);
    setTimeout(() => {
      setUsers(JSON.parse(localStorage.getItem('orbit_users_db') || '[]'));
      setIsLoadingData(false);
    }, 500);
  };

  const handleLogin = (e: React.FormEvent) => {
    e.preventDefault(); setError(null); setIsLoading(true);
    setTimeout(() => {
      if (password === ADMIN_SECRET) { localStorage.setItem(TOKEN_KEY, 'valid_master_session'); setIsAuthenticated(true); setPassword(''); fetchUsers(); } 
      else { setError('Invalid credentials.'); setPassword(''); }
      setIsLoading(false);
    }, 800);
  };

  if (booting) return <div className="fixed inset-0 bg-black flex items-center justify-center text-emerald-500 font-mono z-[9999]">LOADING...</div>;

  if (!isAuthenticated) {
    return (
      <div className="fixed inset-0 bg-black flex items-center justify-center p-4 z-[9999]">
        <div className="w-full max-w-md bg-zinc-950 border border-emerald-500/30 rounded-2xl p-6 shadow-2xl">
          <h1 className="text-xl font-bold text-emerald-400 text-center mb-6">RESTRICTED ACCESS</h1>
          {error && <div className="mb-4 text-xs text-red-400 flex items-center gap-2"><AlertTriangle size={16}/> {error}</div>}
          <form onSubmit={handleLogin} className="space-y-4">
            <input type={showPassword ? 'text' : 'password'} value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Master Key" className="w-full bg-black border border-emerald-500/30 rounded-lg px-4 py-3 text-emerald-300" />
            <button type="submit" disabled={isLoading || !password} className="w-full bg-emerald-500 text-black font-bold py-3 rounded-lg flex justify-center items-center gap-2">{isLoading ? <OrbitSpinner size="sm" className="text-white" /> : <Unlock size={16} />} AUTHENTICATE</button>
          </form>
        </div>
      </div>
    );
  }

  const blockedUsers = users.filter(u => u.status === 'Suspended');

  return (
    <div className="fixed inset-0 bg-zinc-950 text-zinc-300 z-[9999] flex overflow-hidden">
      {isSidebarOpen && <div className="fixed inset-0 bg-black/60 z-40 md:hidden" onClick={() => setIsSidebarOpen(false)} />}
      
      <aside className={`fixed md:static inset-y-0 left-0 z-50 w-64 bg-black border-r border-zinc-800 flex flex-col transform transition-transform ${isSidebarOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'}`}>
        <div className="p-5 border-b border-zinc-800 flex justify-between items-center"><div className="flex items-center gap-2"><ShieldCheck className="text-emerald-400" /><span className="font-bold text-white">MASTER ADMIN</span></div><button onClick={() => setIsSidebarOpen(false)} className="md:hidden"><X size={20} /></button></div>
        <nav className="flex-1 p-3 space-y-1">
          {['overview', 'trades', 'users', 'support', 'upgrade'].map(tab => (
            <button key={tab} onClick={() => { setActiveTab(tab as any); setIsSidebarOpen(false); }} className={`w-full flex items-center gap-3 px-4 py-3 rounded-xl capitalize ${activeTab === tab ? 'bg-emerald-500/10 text-emerald-400' : 'text-zinc-400'}`}>
              {tab === 'overview' && <Activity size={18} />} {tab === 'users' && <Users size={18} />} {tab === 'trades' && <Database size={18} />} {tab === 'support' && <MessageCircle size={18} />} {tab === 'upgrade' && <CreditCard size={18} />} {tab}
            </button>
          ))}
        </nav>
        <div className="p-4 border-t border-zinc-800"><button onClick={() => { localStorage.removeItem(TOKEN_KEY); setIsAuthenticated(false); }} className="w-full flex justify-center py-3 text-red-400 bg-red-500/10 rounded-xl"><LogOut size={16} className="mr-2"/> LOGOUT</button></div>
      </aside>

      <main className="flex-1 flex flex-col overflow-y-auto">
        <header className="h-16 border-b border-zinc-800 flex items-center justify-between px-4 md:px-8">
          <div className="flex items-center gap-3"><button onClick={() => setIsSidebarOpen(true)} className="md:hidden"><Menu size={24} /></button><h2 className="text-lg font-bold capitalize">{activeTab}</h2></div>
        </header>
        
        <div className="p-4 md:p-8">
          {activeTab === 'overview' && (
            <div className="space-y-6">
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                <div className="bg-zinc-900 p-4 rounded-2xl border border-zinc-800"><p className="text-xs text-zinc-400">Total</p><h3 className="text-2xl font-bold text-white">{users.length}</h3></div>
                <div className="bg-zinc-900 p-4 rounded-2xl border border-zinc-800"><p className="text-xs text-zinc-400">Active</p><h3 className="text-2xl font-bold text-emerald-400">{users.filter(u => u.status === 'Active').length}</h3></div>
                <div className="bg-zinc-900 p-4 rounded-2xl border border-zinc-800"><p className="text-xs text-zinc-400">Blocked</p><h3 className="text-2xl font-bold text-red-400">{blockedUsers.length}</h3></div>
                <div className="bg-zinc-900 p-4 rounded-2xl border border-zinc-800"><p className="text-xs text-zinc-400">Uptime</p><h3 className="text-2xl font-bold text-sky-400">99.9%</h3></div>
              </div>
              <div className="bg-zinc-900 border border-zinc-800 rounded-2xl">
                <div className="p-4 border-b border-zinc-800 text-red-400 font-bold flex gap-2"><UserX size={18}/> Blocked Accounts</div>
                {blockedUsers.length === 0 ? <p className="p-6 text-center text-zinc-500">No blocked users.</p> : <div className="p-4">{blockedUsers.map(u => <div key={u.id} className="text-sm border-b border-zinc-800 py-2">{u.email}</div>)}</div>}
              </div>
            </div>
          )}
          {activeTab === 'users' && (
            <div className="bg-zinc-900 rounded-2xl border border-zinc-800 overflow-x-auto">
              {isLoadingData ? <div className="p-8 flex justify-center"><OrbitSpinner size="sm" className="text-white" /></div> : users.length === 0 ? <div className="p-8 text-center text-zinc-500">No users found.</div> : (
                <table className="w-full text-sm text-left"><thead className="bg-black text-zinc-500 text-xs uppercase"><tr><th className="p-4">Email</th><th className="p-4">Plan</th><th className="p-4">Status</th></tr></thead>
                  <tbody>{users.map(u => <tr key={u.id} className="border-b border-zinc-800"><td className="p-4">{u.email}</td><td className="p-4 text-sky-400">{u.plan}</td><td className="p-4 text-emerald-400">{u.status}</td></tr>)}</tbody>
                </table>
              )}
            </div>
          )}
          {['trades', 'support', 'upgrade'].includes(activeTab) && <div className="text-center p-10 border border-zinc-800 rounded-2xl">Under Maintenance</div>}
        </div>
      </main>
    </div>
  );
}

