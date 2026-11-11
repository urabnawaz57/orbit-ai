'use client';

import { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';

export default function AdminPaymentsPage() {
  const router = useRouter();
  const [payments, setPayments] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState('');

  const fetchPayments = async () => {
    const token = localStorage.getItem('orbit_jwt');
    if (!token) {
      router.push('/admin/master');
      return;
    }

    try {
      const res = await fetch('http://localhost:8000/api/admin/payments/pending', {
        headers: { 'Authorization': `Bearer ${token}` }
      });
      const data = await res.json();
      
      if (!res.ok) throw new Error(data.detail || 'Failed to fetch payments');
      setPayments(data.pending_payments || []);
    } catch (err: any) {
      setErrorMsg(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchPayments();
  }, []);

  const handleApprove = async (id: string) => {
    const token = localStorage.getItem('orbit_jwt');
    try {
      const res = await fetch(`http://localhost:8000/api/admin/payments/approve/${id}`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${token}` }
      });
      if (!res.ok) throw new Error('Approval failed');
      
      alert('Payment Approved & User Plan Updated!');
      fetchPayments();
    } catch (err: any) {
      alert(err.message);
    }
  };

  const handleReject = async (id: string) => {
    const token = localStorage.getItem('orbit_jwt');
    try {
      const res = await fetch(`http://localhost:8000/api/admin/payments/reject/${id}`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${token}` }
      });
      if (!res.ok) throw new Error('Rejection failed');
      
      alert('Payment Rejected.');
      fetchPayments();
    } catch (err: any) {
      alert(err.message);
    }
  };

  if (loading) return <div className="p-10 text-white bg-gray-950 min-h-screen">Loading Payments...</div>;

  return (
    <div className="min-h-screen bg-gray-950 text-white p-8">
      <div className="max-w-6xl mx-auto">
        <div className="flex justify-between items-center mb-8 border-b border-gray-800 pb-4">
          <h1 className="text-3xl font-bold text-green-400">PENDING PAYMENTS</h1>
          <button onClick={() => router.push('/admin/master')} className="bg-gray-700 px-4 py-2 rounded text-sm hover:bg-gray-600">
            Back to Dashboard
          </button>
        </div>

        {errorMsg && <p className="text-red-500 mb-4">{errorMsg}</p>}

        <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="bg-gray-800 text-gray-400 text-sm">
                <th className="p-4">Date</th>
                <th className="p-4">User Email</th>
                <th className="p-4">Plan</th>
                <th className="p-4">Amount</th>
                <th className="p-4">Method</th>
                <th className="p-4">Txn ID</th>
                <th className="p-4">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-800">
              {payments.length === 0 ? (
                <tr>
                  <td colSpan={7} className="p-8 text-center text-gray-500">No pending payments found.</td>
                </tr>
              ) : (
                payments.map((p) => (
                  <tr key={p.id} className="hover:bg-gray-800/50 transition">
                    <td className="p-4 text-sm">{new Date(p.created_at).toLocaleDateString()}</td>
                    <td className="p-4 font-medium">{p.user_email}</td>
                    <td className="p-4 uppercase text-blue-400 font-bold">{p.plan_id}</td>
                    <td className="p-4 text-green-400">${p.amount_usd}</td>
                    <td className="p-4">{p.method}</td>
                    <td className="p-4 font-mono text-sm text-gray-400">{p.transaction_id}</td>
                    <td className="p-4 flex gap-2">
                      <button onClick={() => handleApprove(p.id)} className="bg-green-600 hover:bg-green-700 px-3 py-1 rounded text-sm font-bold">
                        Approve
                      </button>
                      <button onClick={() => handleReject(p.id)} className="bg-red-600 hover:bg-red-700 px-3 py-1 rounded text-sm font-bold">
                        Reject
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
