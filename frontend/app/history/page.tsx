'use client';
export default function HistoryPage() {
  return (
    <div className="p-8 max-w-6xl mx-auto">
      <h1 className="text-3xl font-bold mb-6">Document History</h1>
      <div className="bg-white rounded-xl shadow p-6 border border-slate-200 text-center text-slate-500">
        <p>Connect your Supabase database to view your past analysis reports.</p>
        <p className="text-sm mt-2">API Not Available for history fetching.</p>
      </div>
    </div>
  );
}
