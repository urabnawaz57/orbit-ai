'use client';
import { useState } from 'react';
import { CreditCard, CheckCircle2, ShieldCheck, Zap, , Star, Crown } from 'lucide-react';
import OrbitSpinner from '@/components/OrbitSpinner';

export default function BillingPage() {
  const [showCheckout, setShowCheckout] = useState(false);
  const [selectedPlan, setSelectedPlan] = useState<any>(null);
  const [isProcessing, setIsProcessing] = useState(false);

  const plans = [
    { name: 'Starter', price: 0, invoices: 10, icon: <Zap size={20} className="text-slate-500" /> },
    { name: 'Basic', price: 19, invoices: 50, icon: <Star size={20} className="text-blue-400" /> },
    { name: 'Pro', price: 49, invoices: 100, icon: <ShieldCheck size={20} className="text-sky-500" />, popular: true },
    { name: 'Business', price: 99, invoices: 500, icon: <Crown size={20} className="text-amber-500" /> },
  ];

  const handlePayment = (e: any) => {
    e.preventDefault(); setIsProcessing(true);
    setTimeout(() => { alert(`Payment Successful! ${selectedPlan.name} active.`); setShowCheckout(false); setIsProcessing(false); }, 1500);
  };

  return (
    <div className="max-w-7xl mx-auto p-4 md:p-8 space-y-8">
      <h1 className="text-2xl md:text-3xl font-extrabold text-slate-900 text-center">Choose your plan</h1>
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        {plans.map((plan) => (
          <div key={plan.name} className={`bg-white rounded-3xl p-5 border ${plan.popular ? 'border-sky-500 relative shadow-xl' : 'border-slate-200'}`}>
            {plan.popular && <div className="absolute top-0 left-1/2 -translate-x-1/2 -translate-y-1/2 bg-sky-500 text-white text-[10px] px-3 py-1 rounded-full">Popular</div>}
            <div className="mb-4">{plan.icon}</div>
            <h3 className="text-lg font-bold">{plan.name}</h3>
            <div className="my-2"><span className="text-3xl font-extrabold">${plan.price}</span><span className="text-slate-500 text-sm">/mo</span></div>
            <ul className="space-y-2 mb-6 text-sm text-slate-600">
              <li className="flex items-center gap-2"><CheckCircle2 size={16} className="text-emerald-500" /> {plan.invoices} Invoices/mo</li>
            </ul>
            <button onClick={() => { setSelectedPlan(plan); setShowCheckout(true); }} className={`w-full py-2.5 rounded-xl font-bold ${plan.popular ? 'bg-sky-600 text-white' : 'bg-slate-100'}`}>{plan.price === 0 ? 'Current' : 'Upgrade'}</button>
          </div>
        ))}
      </div>
      {showCheckout && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-2xl w-full max-w-md p-6">
            <h2 className="text-xl font-bold mb-4">Checkout: {selectedPlan.name}</h2>
            <form onSubmit={handlePayment} className="space-y-4">
              <input required type="text" placeholder="Card Number" className="w-full px-4 py-3 border rounded-xl" />
              <button type="submit" disabled={isProcessing} className="w-full bg-sky-600 text-white font-bold py-3 rounded-xl flex justify-center">{isProcessing ? <OrbitSpinner size="sm" className="text-white" /> : `Pay $${selectedPlan.price}`}</button>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

