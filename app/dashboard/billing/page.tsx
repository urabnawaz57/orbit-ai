'use client';

import { useState, useEffect } from 'react';
import { 
  CreditCard, 
  CheckCircle2, 
  ShieldCheck, 
  Zap, 
  X, 
  Loader2, 
  AlertTriangle,
  Star,
  Crown
} from 'lucide-react';

type PlanTier = "Starter" | "Basic" | "Pro" | "Business";

interface Plan {
  name: PlanTier;
  price: number;
  limit: number;
  features: string[];
}

const PLANS: Plan[] = [
  {
    name: "Starter",
    price: 0,
    limit: 10,
    features: ["10 Invoices/mo", "1 Team User", "Standard Support", "Basic OCR Extraction"]
  },
  {
    name: "Basic",
    price: 19,
    limit: 50,
    features: ["50 Invoices/mo", "1 Team User", "Email Support", "Advanced OCR Extraction"]
  },
  {
    name: "Pro",
    price: 49,
    limit: 100,
    features: ["100 Invoices/mo", "2 Team Users", "Priority Support", "Sanctions Screening API"]
  },
  {
    name: "Business",
    price: 99,
    limit: 500,
    features: ["500 Invoices/mo", "5 Team Users", "Dedicated Manager", "Custom UCP 600 Rules"]
  }
];

export default function BillingPage() {
  // 1. State Persistence & Usage Fetching
  const [activePlan, setActivePlan] = useState<PlanTier>("Starter");
  const [invoicesUsed, setInvoicesUsed] = useState<number>(0);
  const [isFetchingUsage, setIsFetchingUsage] = useState(true);
  
  // Modal & Payment State
  const [selectedPlan, setSelectedPlan] = useState<Plan | null>(null);
  const [isProcessing, setIsProcessing] = useState(false);
  const [toast, setToast] = useState<{ show: boolean; message: string }>({ show: false, message: '' });
  
  // 2. Card Validation State
  const [cardNumber, setCardNumber] = useState('');
  const [modalError, setModalError] = useState<string | null>(null);

  // Initialize LocalStorage and Simulate Fetch
  useEffect(() => {
    // Load Active Plan
    const savedPlan = localStorage.getItem('orbit_active_plan') as PlanTier;
    if (savedPlan && PLANS.some(p => p.name === savedPlan)) {
      setActivePlan(savedPlan);
    }

    // Simulate Fetching Usage Data
    const timer = setTimeout(() => {
      setInvoicesUsed(12);
      setIsFetchingUsage(false);
    }, 1000);

    return () => clearTimeout(timer);
  }, []);

  const activePlanDetails = PLANS.find(p => p.name === activePlan)!;
  
  // Calculate overage based on fetched data
  const isOverLimit = !isFetchingUsage && invoicesUsed > activePlanDetails.limit;
  const extraInvoices = isOverLimit ? invoicesUsed - activePlanDetails.limit : 0;
  const extraCost = extraInvoices * 0.29;
  const totalMonthlyBill = activePlanDetails.price + extraCost;

  // Prevent background scrolling when modal is open
  useEffect(() => {
    if (selectedPlan) {
      document.body.style.overflow = 'hidden';
    } else {
      document.body.style.overflow = 'unset';
    }
    return () => {
      document.body.style.overflow = 'unset';
    };
  }, [selectedPlan]);

  const handleUpgradeClick = (plan: Plan) => {
    if (plan.name === activePlan) return;
    setSelectedPlan(plan);
    setCardNumber(''); // Reset card on new modal open
    setModalError(null); // Reset errors
  };

  const handlePayment = (e: React.FormEvent) => {
    e.preventDefault();
    setModalError(null);
    
    if (!selectedPlan) return;

    // 2. Basic Card Validation
    if (cardNumber.replace(/\s/g, '').length < 15) {
      setModalError("Please enter a valid card number.");
      return;
    }
    
    setIsProcessing(true);

    // Simulate Payment Gateway API Call
    setTimeout(() => {
      setIsProcessing(false);
      setActivePlan(selectedPlan.name);
      
      // 1. Save to LocalStorage
      localStorage.setItem('orbit_active_plan', selectedPlan.name);
      
      setSelectedPlan(null);
      
      // Show Success Toast
      setToast({ show: true, message: `Successfully upgraded to ${selectedPlan.name}!` });
      setTimeout(() => setToast({ show: false, message: '' }), 4000);
    }, 2000);
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-50 p-6 md:p-8 font-sans">
      <div className="max-w-7xl mx-auto space-y-8">
        
        {/* Header */}
        <div>
          <h1 className="text-3xl font-extrabold tracking-tight">Billing & Subscription</h1>
          <p className="text-slate-400 mt-2">Manage your plan, track usage, and upgrade your limits.</p>
        </div>

        {/* A. Current Plan Banner */}
        <div className="bg-slate-900 border border-slate-800 rounded-3xl p-6 md:p-8 relative overflow-hidden">
          <div className="absolute top-0 right-0 w-64 h-64 bg-sky-500/5 rounded-full blur-3xl -mr-20 -mt-20"></div>
          
          <div className="flex flex-col md:flex-row gap-8 justify-between relative z-10">
            <div className="space-y-4 flex-1">
              <div className="flex items-center gap-3">
                <ShieldCheck className="text-sky-500" size={28} />
                <h2 className="text-2xl font-bold">
                  Active Plan: {isFetchingUsage ? '...' : activePlan}
                </h2>
              </div>

              {/* 3. Skeleton Loader for Usage */}
              {isFetchingUsage ? (
                <div className="animate-pulse space-y-4 pt-2">
                  <div className="h-8 bg-slate-800 rounded-lg w-1/3"></div>
                  <div className="h-2.5 bg-slate-800 rounded-full w-full mt-2"></div>
                  <div className="h-4 bg-slate-800 rounded-lg w-1/2 mt-4"></div>
                </div>
              ) : (
                <>
                  <div className="flex items-center gap-4 text-sm">
                    <span className="bg-slate-800 px-3 py-1 rounded-lg font-mono">
                      {invoicesUsed} / {activePlanDetails.limit} Invoices Used
                    </span>
                    {isOverLimit && (
                      <span className="flex items-center gap-1 text-amber-400 bg-amber-400/10 px-3 py-1 rounded-lg border border-amber-400/20">
                        <AlertTriangle size={14} /> Limit Exceeded
                      </span>
                    )}
                  </div>

                  {/* Progress Bar */}
                  <div className="w-full bg-slate-800 rounded-full h-2.5 mt-2 overflow-hidden">
                    <div 
                      className={`h-2.5 rounded-full ${isOverLimit ? 'bg-red-500' : 'bg-sky-500'}`}
                      style={{ width: `${Math.min((invoicesUsed / activePlanDetails.limit) * 100, 100)}%` }}
                    ></div>
                  </div>

                  {isOverLimit && (
                    <div className="bg-red-500/10 border border-red-500/20 rounded-xl p-4 mt-4 flex items-start gap-3">
                      <AlertTriangle className="text-red-400 shrink-0 mt-0.5" size={18} />
                      <div>
                        <p className="text-sm font-bold text-red-400">Account Limit Reached!</p>
                        <p className="text-xs text-red-300/80 mt-1">
                          You have used {invoicesUsed} invoices. Extra invoices are billed at $0.29 each. Please upgrade your plan immediately to continue processing documents without interruption.
                        </p>
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>

            {/* Bill Breakdown */}
            <div className="bg-slate-950/50 rounded-2xl p-6 border border-slate-800/50 min-w-[280px]">
              <h3 className="text-sm font-bold text-slate-300 mb-4 uppercase tracking-wider">Current Bill Estimate</h3>
              {isFetchingUsage ? (
                <div className="animate-pulse space-y-3">
                  <div className="h-4 bg-slate-800 rounded w-full"></div>
                  <div className="h-4 bg-slate-800 rounded w-2/3"></div>
                  <div className="border-t border-slate-800 pt-3 mt-3">
                    <div className="h-6 bg-slate-800 rounded w-1/2"></div>
                  </div>
                </div>
              ) : (
                <div className="space-y-3 text-sm">
                  <div className="flex justify-between text-slate-400">
                    <span>Base Plan ({activePlan})</span>
                    <span>${activePlanDetails.price.toFixed(2)}</span>
                  </div>
                  {isOverLimit && (
                    <div className="flex justify-between text-amber-400">
                      <span>Overage ({extraInvoices} × $0.29)</span>
                      <span>${extraCost.toFixed(2)}</span>
                    </div>
                  )}
                  <div className="border-t border-slate-800 pt-3 flex justify-between font-bold text-lg text-white">
                    <span>Total Due</span>
                    <span>${totalMonthlyBill.toFixed(2)}</span>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* B. Available Plans Grid */}
        <div>
          <h2 className="text-xl font-bold mb-6">Available Plans</h2>
          <div className="grid md:grid-cols-2 lg:grid-cols-4 gap-6">
            {PLANS.map((plan) => {
              const isActive = plan.name === activePlan;
              const isPopular = plan.name === 'Pro';
              
              return (
                <div 
                  key={plan.name} 
                  className={`bg-slate-900 rounded-3xl p-6 border flex flex-col relative transition-all ${
                    isActive ? 'border-sky-500/50 shadow-lg shadow-sky-500/10' : 
                    isPopular ? 'border-slate-700 hover:border-slate-600' : 
                    'border-slate-800 hover:border-slate-700'
                  }`}
                >
                  {isPopular && !isActive && (
                    <div className="absolute top-0 left-1/2 -translate-x-1/2 -translate-y-1/2 bg-sky-500 text-white text-[10px] font-bold px-3 py-1 rounded-full uppercase tracking-wider">
                      Most Popular
                    </div>
                  )}
                  
                  <div className="mb-6">
                    <div className="flex items-center gap-2 mb-2">
                      {plan.name === 'Starter' && <Zap size={18} className="text-slate-400" />}
                      {plan.name === 'Basic' && <Star size={18} className="text-blue-400" />}
                      {plan.name === 'Pro' && <ShieldCheck size={18} className="text-sky-400" />}
                      {plan.name === 'Business' && <Crown size={18} className="text-amber-400" />}
                      <h3 className="text-lg font-bold">{plan.name}</h3>
                    </div>
                    <div className="text-3xl font-extrabold">
                      ${plan.price}<span className="text-sm text-slate-500 font-normal">/mo</span>
                    </div>
                  </div>

                  <ul className="space-y-3 mb-8 flex-1">
                    {plan.features.map((feature, i) => (
                      <li key={i} className="flex items-start gap-2 text-sm text-slate-300">
                        <CheckCircle2 size={16} className="text-sky-500 shrink-0 mt-0.5" />
                        <span>{feature}</span>
                      </li>
                    ))}
                  </ul>

                  <button
                    onClick={() => handleUpgradeClick(plan)}
                    disabled={isActive || isFetchingUsage}
                    className={`w-full py-3 rounded-xl font-bold text-sm transition-all ${
                      isActive || isFetchingUsage
                        ? 'bg-slate-800 text-slate-500 cursor-not-allowed' 
                        : 'bg-white text-slate-900 hover:bg-slate-200'
                    }`}
                  >
                    {isActive ? 'Current Plan' : 'Upgrade'}
                  </button>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* C. Payment Gateway Modal */}
      {selectedPlan && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm">
          <div className="bg-slate-950 border border-slate-800 rounded-3xl w-full max-w-md overflow-hidden shadow-2xl">
            <div className="flex items-center justify-between p-6 border-b border-slate-800">
              <div>
                <h3 className="text-xl font-bold">Secure Checkout</h3>
                <p className="text-sm text-slate-400 mt-1">Upgrading to {selectedPlan.name} Plan</p>
              </div>
              <button 
                onClick={() => !isProcessing && setSelectedPlan(null)}
                className="text-slate-500 hover:text-white transition-colors p-2"
                disabled={isProcessing}
              >
                <X size={20} />
              </button>
            </div>

            <form onSubmit={handlePayment} className="p-6 space-y-4">
              {modalError && (
                <div className="bg-red-500/10 border border-red-500/20 rounded-xl p-3 flex items-start gap-2">
                  <AlertTriangle className="text-red-400 shrink-0 mt-0.5" size={16} />
                  <p className="text-sm text-red-400 font-medium">{modalError}</p>
                </div>
              )}

              <div className="bg-sky-500/10 border border-sky-500/20 rounded-xl p-4 flex justify-between items-center mb-2">
                <span className="text-sm font-medium text-sky-400">Total Amount</span>
                <span className="text-xl font-bold text-sky-400">${selectedPlan.price.toFixed(2)}</span>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1">Cardholder Name</label>
                <input required type="text" placeholder="John Doe" className="w-full bg-slate-900 border border-slate-800 rounded-xl px-4 py-3 text-sm focus:outline-none focus:border-sky-500 transition-colors" />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1">Card Number</label>
                <div className="relative">
                  <CreditCard className="absolute left-3 top-3.5 text-slate-500" size={18} />
                  <input 
                    required 
                    type="text" 
                    placeholder="4242 4242 4242 4242" 
                    maxLength={19} 
                    value={cardNumber}
                    onChange={(e) => setCardNumber(e.target.value)}
                    className="w-full bg-slate-900 border border-slate-800 rounded-xl pl-10 pr-4 py-3 text-sm focus:outline-none focus:border-sky-500 transition-colors" 
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Expiry Date</label>
                  <input required type="text" placeholder="MM/YY" maxLength={5} className="w-full bg-slate-900 border border-slate-800 rounded-xl px-4 py-3 text-sm focus:outline-none focus:border-sky-500 transition-colors" />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">CVC</label>
                  <input required type="text" placeholder="123" maxLength={4} className="w-full bg-slate-900 border border-slate-800 rounded-xl px-4 py-3 text-sm focus:outline-none focus:border-sky-500 transition-colors" />
                </div>
              </div>

              <button 
                type="submit" 
                disabled={isProcessing}
                className="w-full mt-6 bg-sky-600 hover:bg-sky-500 text-white font-bold py-3.5 rounded-xl transition-all flex items-center justify-center gap-2 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {isProcessing ? (
                  <>
                    <Loader2 size={20} className="animate-spin" />
                    Processing Payment...
                  </>
                ) : (
                  `Pay $${selectedPlan.price.toFixed(2)}`
                )}
              </button>
              <p className="text-center text-xs text-slate-500 flex items-center justify-center gap-1 mt-4">
                <ShieldCheck size={12} /> Payments are encrypted and secure
              </p>
            </form>
          </div>
        </div>
      )}

      {/* Success Toast */}
      {toast.show && (
        <div className="fixed bottom-6 right-6 z-50 bg-emerald-500 text-white px-6 py-4 rounded-xl shadow-2xl flex items-center gap-3 animate-in slide-in-from-bottom-5 fade-in duration-300">
          <CheckCircle2 size={24} />
          <div>
            <p className="font-bold">Payment Successful</p>
            <p className="text-sm text-emerald-50">{toast.message}</p>
          </div>
        </div>
      )}
    </div>
  );
}
