'use client';

import { useState, useEffect } from 'react';
import { CreditCard, CheckCircle2, XCircle, X, Eye, Loader2 } from 'lucide-react';

interface PaymentRequest {
  id: string;
  user: string;
  planId: string;
  planName: string;
  amountUSD: number;
  method: string;
  transactionId: string;
  screenshotBase64: string;
  status: string;
  date: string;
}

export default function UpgradeRequests() {
  const [requests, setRequests] = useState<PaymentRequest[]>([]);
  const [selectedReq, setSelectedReq] = useState<PaymentRequest | null>(null);
  const [isProcessing, setIsProcessing] = useState(false);
  const [toast, setToast] = useState<{ type: 'success' | 'error'; msg: string } | null>(null);

  const loadRequests = () => {
    try {
      const stored = localStorage.getItem('orbit_pending_payments');
      if (stored) setRequests(JSON.parse(stored));
    } catch (e) {
      console.error("Failed to parse pending payments", e);
    }
  };

  useEffect(() => {
    loadRequests();
    const interval = setInterval(loadRequests, 3000);
    return () => clearInterval(interval);
  }, []);

  const handleAction = (id: string, action: 'approve' | 'reject') => {
    setIsProcessing(true);
    
    setTimeout(() => {
      // Find the request before deleting
      const reqToApprove = requests.find(r => r.id === id);

      const updated = requests.filter(r => r.id !== id);
      setRequests(updated);
      localStorage.setItem('orbit_pending_payments', JSON.stringify(updated));
      
      // 🔥 MAIN LOGIC: If Approved, update the active plan in localStorage
      if (action === 'approve' && reqToApprove) {
        localStorage.setItem('orbit_active_plan', reqToApprove.planName);
      }

      setSelectedReq(null);
      setIsProcessing(false);
      
      setToast({
        type: action === 'approve' ? 'success' : 'error',
        msg: action === 'approve' ? `User upgraded to ${reqToApprove?.planName} successfully!` : 'Payment Request Rejected.'
      });

      setTimeout(() => setToast(null), 3500);
    }, 1000);
  };

  return (
    <div className="animate-in fade-in duration-300 relative h-full">
      {toast && (
        <div className={`fixed top-6 right-6 z-[100000] px-6 py-4 rounded-xl shadow-2xl flex items-center gap-3 text-white font-bold text-sm ${toast.type === 'success' ? 'bg-emerald-600' : 'bg-red-600'}`}>
          {toast.type === 'success' ? <CheckCircle2 size={20} /> : <XCircle size={20} />}
          {toast.msg}
        </div>
      )}

      <div className="bg-zinc-900 border border-zinc-800 rounded-2xl overflow-hidden shadow-xl">
        <div className="p-5 border-b border-zinc-800 flex justify-between items-center bg-zinc-950">
          <h3 className="font-bold text-white flex items-center gap-2 text-lg">
            <CreditCard className="text-emerald-400" size={20} /> Pending Payment Approvals
          </h3>
          <span className="bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 px-3 py-1 rounded-full text-xs font-bold">
            {requests.length} Pending
          </span>
        </div>

        {requests.length === 0 ? (
          <div className="p-16 flex flex-col items-center justify-center text-zinc-500">
            <CheckCircle2 size={48} className="mb-4 opacity-20 text-emerald-500" />
            <p className="text-lg font-medium text-zinc-400">All caught up!</p>
            <p className="text-sm mt-1">No pending upgrade requests at the moment.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm whitespace-nowrap">
              <thead className="bg-black/50 text-zinc-400 text-xs uppercase tracking-wider border-b border-zinc-800">
                <tr>
                  <th className="p-4">User Email</th>
                  <th className="p-4">Requested Plan</th>
                  <th className="p-4">Amount</th>
                  <th className="p-4">Method</th>
                  <th className="p-4">Date</th>
                  <th className="p-4 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800">
                {requests.map(req => (
                  <tr key={req.id} className="hover:bg-zinc-800/50 transition-colors">
                    <td className="p-4 font-bold text-white">{req.user}</td>
                    <td className="p-4 text-sky-400 font-bold">{req.planName}</td>
                    <td className="p-4 text-emerald-400 font-bold">${req.amountUSD}</td>
                    <td className="p-4 text-zinc-400 font-mono text-xs">{req.method}</td>
                    <td className="p-4 text-zinc-500 text-xs">{new Date(req.date).toLocaleDateString()}</td>
                    <td className="p-4 text-right">
                      <button onClick={() => setSelectedReq(req)} className="bg-zinc-800 hover:bg-zinc-700 text-white px-4 py-2 rounded-lg text-xs font-bold transition-colors inline-flex items-center gap-2">
                        <Eye size={14} /> View Details
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {selectedReq && (
        <div className="fixed inset-0 z-[10000] flex items-center justify-center p-4 bg-black/80 backdrop-blur-sm">
          <div className="bg-zinc-950 border border-zinc-800 rounded-3xl w-full max-w-2xl overflow-hidden shadow-2xl animate-in zoom-in-95 duration-200">
            <div className="flex items-center justify-between p-6 border-b border-zinc-800 bg-zinc-900/50">
              <div>
                <h3 className="text-xl font-bold text-white">Verify Payment</h3>
                <p className="text-sm text-zinc-400 font-mono mt-1">Request ID: {selectedReq.id}</p>
              </div>
              <button onClick={() => !isProcessing && setSelectedReq(null)} className="text-zinc-500 hover:text-white bg-zinc-900 p-2 rounded-xl transition-colors">
                <X size={20} />
              </button>
            </div>

            <div className="p-6 grid grid-cols-1 md:grid-cols-2 gap-6">
              <div className="space-y-4">
                <div>
                  <p className="text-xs text-zinc-500 uppercase tracking-wider mb-1">User</p>
                  <p className="text-sm font-bold text-white">{selectedReq.user}</p>
                </div>
                <div>
                  <p className="text-xs text-zinc-500 uppercase tracking-wider mb-1">Plan Request</p>
                  <p className="text-sm font-bold text-sky-400">{selectedReq.planName} (${selectedReq.amountUSD})</p>
                </div>
                <div>
                  <p className="text-xs text-zinc-500 uppercase tracking-wider mb-1">Payment Method</p>
                  <p className="text-sm font-bold text-zinc-300">{selectedReq.method}</p>
                </div>
                <div>
                  <p className="text-xs text-zinc-500 uppercase tracking-wider mb-1">Transaction ID</p>
                  <p className="text-sm font-mono text-emerald-400 bg-emerald-500/10 p-2 rounded border border-emerald-500/20 break-all">{selectedReq.transactionId}</p>
                </div>
              </div>

              <div className="space-y-2">
                <p className="text-xs text-zinc-500 uppercase tracking-wider">Payment Proof</p>
                <div className="border border-zinc-700 rounded-xl overflow-hidden bg-zinc-900 flex items-center justify-center min-h-[200px]">
                  {selectedReq.screenshotBase64 ? (
                    <img src={selectedReq.screenshotBase64} alt="Payment Screenshot" className="w-full h-auto max-h-[300px] object-contain" />
                  ) : (
                    <p className="text-zinc-600 text-sm">No screenshot attached</p>
                  )}
                </div>
              </div>
            </div>

            <div className="p-6 border-t border-zinc-800 bg-zinc-900/50 flex justify-end gap-3">
              <button onClick={() => handleAction(selectedReq.id, 'reject')} disabled={isProcessing} className="px-6 py-2.5 rounded-xl font-bold text-sm bg-red-500/10 text-red-400 hover:bg-red-500/20 transition-colors disabled:opacity-50">
                Reject Request
              </button>
              <button onClick={() => handleAction(selectedReq.id, 'approve')} disabled={isProcessing} className="bg-emerald-500 hover:bg-emerald-400 text-black px-8 py-2.5 rounded-xl font-bold text-sm transition-colors flex items-center gap-2 disabled:opacity-50">
                {isProcessing ? <Loader2 size={16} className="animate-spin" /> : <CheckCircle2 size={16} />}
                Approve Payment
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
