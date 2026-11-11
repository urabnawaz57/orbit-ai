'use client';
import { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';

export default function MasterAdminPage() {
  const router = useRouter();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState('overview');

  useEffect(() => {
    const fetchSecureData = async () => {
      try {
        const res = await fetch('https://orbit-ai-2j6f.onrender.com/api/superadmin/secret-dashboard', {
          method: 'GET',
          credentials: 'include',
        });

        if (res.status === 403 || res.status === 401) {
          document.cookie = "admin_token=; expires=Thu, 01 Jan 1970 00:00:00 UTC; path=/;";
          router.push('/login');
          return;
        }

        const result = await res.json();
        setData(result.data);
      } catch (err) {
        router.push('/login');
      } finally {
        setLoading(false);
      }
    };
    fetchSecureData();
  }, [router]);

  if (loading) return <div className="min-h-screen bg-gray-950 text-white flex items-center justify-center">Verifying Security Clearance...</div>;

  return (
    <div className="min-h-screen bg-gray-950 text-white flex flex-col md:flex-row relative pb-20 md:pb-0 w-full overflow-x-hidden">
      
      {/* DESKTOP SIDEBAR (Hidden on Mobile) */}
      <div className="hidden md:flex flex-col w-64 bg-black border-r border-gray-800 p-6 h-screen sticky top-0 shrink-0">
        <h1 className="text-xl font-bold text-green-400 mb-10 flex items-center gap-2">
          <span className="text-2xl">???</span> MASTER ADMIN
        </h1>
        <nav className="flex-1 space-y-2">
          <button onClick={() => setActiveTab('overview')} className={`w-full text-left p-3 rounded-lg transition ${activeTab === 'overview' ? 'bg-gray-800 text-green-400' : 'text-gray-400 hover:text-white'}`}>?? Overview</button>
          <button onClick={() => setActiveTab('trades')} className={`w-full text-left p-3 rounded-lg transition ${activeTab === 'trades' ? 'bg-gray-800 text-green-400' : 'text-gray-400 hover:text-white'}`}>?? Trades</button>
          <button onClick={() => setActiveTab('users')} className={`w-full text-left p-3 rounded-lg transition ${activeTab === 'users' ? 'bg-gray-800 text-green-400' : 'text-gray-400 hover:text-white'}`}>?? Users</button>
          <button onClick={() => setActiveTab('support')} className={`w-full text-left p-3 rounded-lg transition ${activeTab === 'support' ? 'bg-gray-800 text-green-400' : 'text-gray-400 hover:text-white'}`}>?? Support Chat</button>
        </nav>
        <button onClick={() => { document.cookie = "admin_token=; expires=Thu, 01 Jan 1970 00:00:00 UTC; path=/;"; router.push('/login'); }} className="mt-auto text-left text-red-500 p-3 hover:bg-red-500/10 rounded-lg">?? LOGOUT</button>
      </div>

      {/* MAIN CONTENT AREA */}
      <div className="flex-1 p-4 md:p-8 w-full">
        {/* Mobile Header */}
        <div className="md:hidden flex justify-between items-center mb-6 pb-4 border-b border-gray-800">
          <h1 className="text-lg font-bold text-green-400">MASTER ADMIN</h1>
          <button onClick={() => { document.cookie = "admin_token=; expires=Thu, 01 Jan 1970 00:00:00 UTC; path=/;"; router.push('/login'); }} className="text-red-500 text-sm">Logout</button>
        </div>

        {activeTab === 'overview' && (
          <div className="w-full">
            <h2 className="text-2xl font-bold mb-4">Overview</h2>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3 md:gap-4">
              <div className="bg-gray-900 border border-gray-800 p-4 md:p-6 rounded-2xl">
                <p className="text-gray-400 text-xs md:text-sm">Total Users</p>
                <p className="text-xl md:text-3xl font-bold text-white mt-1">0</p>
              </div>
              <div className="bg-gray-900 border border-gray-800 p-4 md:p-6 rounded-2xl">
                <p className="text-gray-400 text-xs md:text-sm">Active Users</p>
                <p className="text-xl md:text-3xl font-bold text-green-400 mt-1">0</p>
              </div>
              <div className="bg-gray-900 border border-gray-800 p-4 md:p-6 rounded-2xl">
                <p className="text-gray-400 text-xs md:text-sm">Blocked Users</p>
                <p className="text-xl md:text-3xl font-bold text-red-500 mt-1">0</p>
              </div>
              <div className="bg-gray-900 border border-gray-800 p-4 md:p-6 rounded-2xl">
                <p className="text-gray-400 text-xs md:text-sm">System Uptime</p>
                <p className="text-xl md:text-3xl font-bold text-blue-400 mt-1">99.9%</p>
              </div>
            </div>
          </div>
        )}

        {activeTab === 'support' && (
          <div className="flex flex-col items-center justify-center h-[50vh] text-gray-500">
            <span className="text-5xl mb-4">??</span>
            <p>Module (Support) is under maintenance.</p>
          </div>
        )}
        
        {activeTab === 'trades' && <div className="text-gray-500">Trades Data Yahan Aayega</div>}
        {activeTab === 'users' && <div className="text-gray-500">Users Data Yahan Aayega</div>}
      </div>

      {/* MOBILE BOTTOM NAVIGATION (Fixed at bottom) */}
      <div className="md:hidden fixed bottom-0 left-0 right-0 bg-black border-t border-gray-800 flex justify-around p-2 z-50 w-full">
        <button onClick={() => setActiveTab('overview')} className={`flex flex-col items-center p-1 w-1/4 ${activeTab === 'overview' ? 'text-green-400' : 'text-gray-500'}`}>
          <span className="text-xl">??</span><span className="text-[10px] mt-1">Overview</span>
        </button>
        <button onClick={() => setActiveTab('trades')} className={`flex flex-col items-center p-1 w-1/4 ${activeTab === 'trades' ? 'text-green-400' : 'text-gray-500'}`}>
          <span className="text-xl">??</span><span className="text-[10px] mt-1">Trades</span>
        </button>
        <button onClick={() => setActiveTab('users')} className={`flex flex-col items-center p-1 w-1/4 ${activeTab === 'users' ? 'text-green-400' : 'text-gray-500'}`}>
          <span className="text-xl">??</span><span className="text-[10px] mt-1">Users</span>
        </button>
        <button onClick={() => setActiveTab('support')} className={`flex flex-col items-center p-1 w-1/4 ${activeTab === 'support' ? 'text-green-400' : 'text-gray-500'}`}>
          <span className="text-xl">??</span><span className="text-[10px] mt-1">Support</span>
        </button>
      </div>

    </div>
  );
}
