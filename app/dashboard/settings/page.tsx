"use client";

import React, { useState, useEffect, useRef } from "react";
import { Building2, Users, CreditCard, Plus, Save, X, CheckCircle2, AlertTriangle, Loader2, Shield, Mail, ShieldCheck, CheckCircle } from "lucide-react";

type TabKey = "company" | "team" | "billing";
type InviteRole = "Viewer" | "Manager" | "Admin";

interface CompanyData { name: string; registration: string; address: string; country: string; }
interface TeamMember { id: string; name: string; email: string; role: InviteRole; status: "Active" | "Pending" | "Inactive"; }
interface InviteData { name: string; email: string; role: InviteRole; }
interface ToastState { message: string; type: "success" | "error"; }

const INITIAL_COMPANY: CompanyData = {
  name: "Orbit AI Enterprises", registration: "NTN-4567890-1",
  address: "Suite 1200, Business Bay, Tower A, Karachi", country: "PK",
};

const PLANS = [
  { id: "free", name: "Starter", priceUSD: 0, scans: 10, team: 1, features: ["10 Scans/mo", "1 Team Member", "Basic Compliance"] },
  { id: "basic", name: "Basic", priceUSD: 29, scans: 50, team: 3, features: ["50 Scans/mo", "3 Team Members", "UCP 600 Rules"] },
  { id: "pro", name: "Pro", priceUSD: 49, scans: 200, team: 5, features: ["200 Scans/mo", "5 Team Members", "Priority Support"] },
  { id: "business", name: "Business", priceUSD: 99, scans: 500, team: 10, features: ["500 Scans/mo", "10 Team Members", "API Access"] },
  { id: "enterprise", name: "Enterprise", priceUSD: 199, scans: 2000, team: 50, features: ["2000 Scans/mo", "50 Team Members", "Dedicated Manager"] },
];

const OVERAGE_PRICE_USD = 0.29;
const CURRENCY_RATES: Record<string, { symbol: string, rate: number }> = {
  PK: { symbol: "Rs ", rate: 280 }, US: { symbol: "$", rate: 1 }, EU: { symbol: "€", rate: 0.92 },
  UK: { symbol: "£", rate: 0.79 }, GCC: { symbol: "AED ", rate: 3.67 }, CN: { symbol: "¥", rate: 7.23 },
};

export default function SettingsPage() {
  const [activeTab, setActiveTab] = useState<TabKey>("billing");
  const [company, setCompany] = useState<CompanyData>(INITIAL_COMPANY);
  const [team, setTeam] = useState<TeamMember[]>([]); 
  
  const [isInviteModalOpen, setIsInviteModalOpen] = useState(false);
  const [isPricingModalOpen, setIsPricingModalOpen] = useState(false);
  const [isPaymentModalOpen, setIsPaymentModalOpen] = useState(false);
  
  const [inviteData, setInviteData] = useState<InviteData>({ name: "", email: "", role: "Viewer" });
  
  const [currentPlanId, setCurrentPlanId] = useState("free");
  const [scansUsed, setScansUsed] = useState(0);
  const [cycleEndDate, setCycleEndDate] = useState<string>("");
  
  // Checkout State
  const [planForCheckout, setPlanForCheckout] = useState<string | null>(null);

  const [isSaving, setIsSaving] = useState(false);
  const [isInviting, setIsInviting] = useState(false);
  const [isProcessingPayment, setIsProcessingPayment] = useState(false);
  const [toast, setToast] = useState<ToastState | null>(null);

  const isMounted = useRef(true);
  useEffect(() => { return () => { isMounted.current = false; }; }, []);

  // Load & Reset Logic
  useEffect(() => {
    const savedPlan = localStorage.getItem("orbit_plan") || "free";
    const savedScans = parseInt(localStorage.getItem("orbit_scans") || "0", 10);
    const savedDate = localStorage.getItem("orbit_cycle_end");

    const now = new Date();
    if (!savedDate || new Date(savedDate) < now) {
      const nextMonth = new Date();
      nextMonth.setDate(now.getDate() + 30);
      localStorage.setItem("orbit_cycle_end", nextMonth.toISOString());
      localStorage.setItem("orbit_scans", "0");
      setCycleEndDate(nextMonth.toLocaleDateString());
      setScansUsed(0);
    } else {
      setCycleEndDate(new Date(savedDate).toLocaleDateString());
      setScansUsed(savedScans);
    }
    setCurrentPlanId(savedPlan);
  }, []);

  useEffect(() => {
    if (toast) { const t = setTimeout(() => setToast(null), 3000); return () => clearTimeout(t); }
  }, [toast]);

  const currentPlan = PLANS.find(p => p.id === currentPlanId) || PLANS[0];
  const currency = CURRENCY_RATES[company.country] || CURRENCY_RATES.US;
  const checkoutPlan = PLANS.find(p => p.id === planForCheckout);

  const formatPrice = (usdPrice: number) => {
    const localPrice = usdPrice * currency.rate;
    if (company.country === "PK") return `$${usdPrice} <span class="text-xs text-white/50 font-normal">(Rs ${localPrice.toFixed(0)})</span>`;
    return `${currency.symbol}${localPrice.toFixed(0)}`;
  };

  // 1. SELECT PLAN LOGIC (Opens Checkout if paid)
  const handleSelectPlanClick = (planId: string) => {
    if (planId === currentPlanId) return;

    const plan = PLANS.find(p => p.id === planId);
    if (plan?.priceUSD === 0) {
      // Free plan: Direct change
      executePlanChange(planId);
    } else {
      // Paid plan: Open Checkout
      setPlanForCheckout(planId);
      setIsPaymentModalOpen(true);
    }
  };

  // 2. EXECUTE PLAN CHANGE (Resets Scans)
  const executePlanChange = async (planId: string) => {
    setIsProcessingPayment(true);
    await new Promise((r) => setTimeout(r, 2000)); // Simulate API call
    
    setCurrentPlanId(planId);
    localStorage.setItem("orbit_plan", planId);
    
    // Reset scans on plan change
    setScansUsed(0);
    localStorage.setItem("orbit_scans", "0");
    
    setIsProcessingPayment(false);
    setIsPricingModalOpen(false);
    setIsPaymentModalOpen(false);
    setPlanForCheckout(null);
    setToast({ message: `Successfully upgraded to ${PLANS.find(p => p.id === planId)?.name} plan!`, type: "success" });
  };

  // 3. UPDATE CARD (From Billing Tab)
  const handleUpdateCard = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsProcessingPayment(true);
    await new Promise((r) => setTimeout(r, 1500));
    setIsProcessingPayment(false);
    setIsPaymentModalOpen(false);
    setPlanForCheckout(null);
    setToast({ message: "Payment method updated securely.", type: "success" });
  };

  const handleSaveCompany = async (e: React.FormEvent) => {
    e.preventDefault(); setIsSaving(true);
    await new Promise((r) => setTimeout(r, 800));
    if (!isMounted.current) return;
    setIsSaving(false); setToast({ message: "Company settings saved.", type: "success" });
  };

  const handleInviteMember = async (e: React.FormEvent) => {
    e.preventDefault(); setIsInviting(true);
    await new Promise((r) => setTimeout(r, 1200));
    setTeam((prev) => [...prev, { id: Date.now().toString(), ...inviteData, status: "Pending" }]);
    setIsInviting(false); setIsInviteModalOpen(false);
    setToast({ message: `Invitation sent to ${inviteData.email}`, type: "success" });
    setInviteData({ name: "", email: "", role: "Viewer" });
  };

  const TABS: { key: TabKey; label: string; icon: React.ElementType }[] = [
    { key: "company", label: "Company Profile", icon: Building2 },
    { key: "team", label: "Team Members", icon: Users },
    { key: "billing", label: "Billing & Plan", icon: CreditCard },
  ];

  const isLimitReached = scansUsed >= currentPlan.scans;

  return (
    <div className="p-6 sm:p-8 max-w-7xl mx-auto space-y-8 animate-in fade-in duration-500">
      <div>
        <h1 className="text-2xl font-extrabold text-slate-900 tracking-tight">Settings</h1>
        <p className="text-sm text-slate-500 mt-1">Manage your workspace, team access, and billing.</p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-4 gap-8">
        <div className="lg:col-span-1 space-y-2">
          {TABS.map((tab) => (
            <button key={tab.key} onClick={() => setActiveTab(tab.key)} className={`w-full flex items-center gap-3 px-4 py-3 text-sm rounded-xl transition-all text-left font-medium ${activeTab === tab.key ? "bg-white border border-slate-200 text-sky-600 font-bold shadow-sm" : "bg-transparent hover:bg-slate-100 text-slate-600"}`}>
              <tab.icon className={`w-4 h-4 ${activeTab === tab.key ? "text-sky-600" : "text-slate-400"}`} /> {tab.label}
            </button>
          ))}
        </div>

        <div className="lg:col-span-3 space-y-6">
          {activeTab === "company" && (
             <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 sm:p-8">
               <h3 className="text-lg font-bold text-slate-900 mb-6">Company Profile</h3>
               <form onSubmit={handleSaveCompany} className="space-y-5">
                 <div>
                   <label className="block text-sm font-semibold text-slate-700 mb-1.5">Company Name</label>
                   <input type="text" name="name" value={company.name} onChange={(e) => setCompany({...company, name: e.target.value})} className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:ring-2 focus:ring-sky-500 outline-none" />
                 </div>
                 <div>
                   <label className="block text-sm font-semibold text-slate-700 mb-1.5">Country (Changes Billing Currency)</label>
                   <select name="country" value={company.country} onChange={(e) => setCompany({...company, country: e.target.value})} className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm bg-white focus:ring-2 focus:ring-sky-500 outline-none">
                     <option value="PK">Pakistan (PKR)</option>
                     <option value="US">United States (USD)</option>
                     <option value="EU">European Union (EUR)</option>
                     <option value="UK">United Kingdom (GBP)</option>
                   </select>
                 </div>
                 <div className="flex justify-end pt-4 border-t border-slate-100">
                   <button type="submit" disabled={isSaving} className="px-6 py-2.5 bg-sky-600 hover:bg-sky-700 text-white font-bold text-sm rounded-xl transition-all">
                     {isSaving ? "Saving..." : "Save Changes"}
                   </button>
                 </div>
               </form>
             </div>
          )}

          {activeTab === "team" && (
            <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
              <div className="p-6 border-b border-slate-100 flex justify-between items-center">
                <h3 className="text-lg font-bold text-slate-900">Team Members</h3>
                <button onClick={() => setIsInviteModalOpen(true)} className="flex items-center gap-2 px-4 py-2 bg-sky-600 hover:bg-sky-700 text-white font-bold text-sm rounded-xl"><Plus className="w-4 h-4" /> Invite Member</button>
              </div>
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 border-b border-slate-200 text-slate-500">
                  <tr><th className="px-6 py-4">Name</th><th className="px-6 py-4">Email</th><th className="px-6 py-4">Role</th><th className="px-6 py-4">Status</th></tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {team.length === 0 ? <tr><td colSpan={4} className="px-6 py-12 text-center text-slate-400">No team members yet.</td></tr> : 
                    team.map((m) => (
                      <tr key={m.id}>
                        <td className="px-6 py-4 font-semibold text-slate-800">{m.name}</td>
                        <td className="px-6 py-4 text-slate-600">{m.email}</td>
                        <td className="px-6 py-4 text-slate-600">{m.role}</td>
                        <td className="px-6 py-4"><span className="px-2 py-1 rounded-full text-xs font-bold border bg-amber-50 text-amber-700 border-amber-200">{m.status}</span></td>
                      </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {activeTab === "billing" && (
            <div className="space-y-6">
              <div className={`rounded-2xl p-6 sm:p-8 text-white flex flex-col sm:flex-row sm:items-center justify-between gap-6 shadow-md ${isLimitReached ? "bg-gradient-to-br from-rose-600 to-red-700" : "bg-gradient-to-br from-slate-900 to-slate-800"}`}>
                <div>
                  <div className="flex items-center gap-2 mb-2">
                    <span className="px-2.5 py-1 bg-white/20 text-white text-[10px] font-bold uppercase rounded-lg border border-white/30">Active</span>
                    {isLimitReached && <span className="px-2.5 py-1 bg-black/30 text-rose-200 text-[10px] font-bold uppercase rounded-lg">Limit Reached</span>}
                  </div>
                  <h4 className="text-3xl font-extrabold">{currentPlan.name} Plan</h4>
                  <p className="text-sm text-white/80 mt-2">{currentPlan.features.join(" · ")}</p>
                  <p className="text-xs text-white/60 mt-2 font-semibold bg-white/10 inline-block px-3 py-1 rounded-lg">Extra Invoices: ${OVERAGE_PRICE_USD} / each</p>
                </div>
                <div className="flex flex-col items-start sm:items-end gap-3">
                  <p className="text-3xl font-bold" dangerouslySetInnerHTML={{ __html: formatPrice(currentPlan.priceUSD) }} />
                  <button onClick={() => setIsPricingModalOpen(true)} className="px-6 py-2.5 bg-white text-slate-900 font-bold text-sm rounded-xl hover:bg-slate-100 transition-colors shadow-sm">Manage Subscription</button>
                </div>
              </div>

              <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6">
                <div className="flex justify-between items-center mb-6">
                  <div>
                    <h3 className="text-lg font-bold text-slate-900">Usage & Limits</h3>
                    <p className="text-sm text-slate-500">Resets on {cycleEndDate}</p>
                  </div>
                </div>
                
                <div className="space-y-6">
                  <div>
                    <div className="flex justify-between items-end mb-2">
                      <p className="text-sm font-bold text-slate-800">Document Scans</p>
                      <p className="text-sm text-slate-700"><span className={`font-bold ${isLimitReached ? "text-rose-600" : "text-sky-600"}`}>{scansUsed}</span> / {currentPlan.scans}</p>
                    </div>
                    <div className="w-full bg-slate-100 rounded-full h-3">
                      <div className={`h-3 rounded-full transition-all duration-500 ${isLimitReached ? "bg-rose-500" : "bg-sky-500"}`} style={{ width: `${Math.min((scansUsed / currentPlan.scans) * 100, 100)}%` }}></div>
                    </div>
                    {isLimitReached && <p className="text-xs text-rose-600 font-semibold mt-2">Limit reached. Upgrade or purchase extra scans.</p>}
                  </div>
                </div>
              </div>

              <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6">
                <h3 className="text-lg font-bold text-slate-900 mb-4">Payment Method</h3>
                <div className="flex items-center justify-between p-4 border border-slate-200 rounded-xl bg-slate-50">
                  <div className="flex items-center gap-3"><CreditCard className="w-8 h-8 text-slate-400" /><div><p className="text-sm font-bold text-slate-800">Visa ending in 4242</p><p className="text-xs text-slate-500">Expires 12/2028</p></div></div>
                  <button onClick={() => { setPlanForCheckout(null); setIsPaymentModalOpen(true); }} className="text-sm font-semibold text-sky-600 hover:text-sky-700">Update</button>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* PRICING MODAL */}
      {isPricingModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm animate-in fade-in">
          <div className="bg-slate-50 rounded-3xl shadow-2xl w-full max-w-5xl max-h-[90vh] overflow-y-auto animate-in zoom-in-95">
            <div className="p-6 sm:p-8 border-b border-slate-200 flex justify-between items-center bg-white sticky top-0 z-10">
              <div>
                <h2 className="text-2xl font-extrabold text-slate-900">Choose Your Plan</h2>
                <p className="text-sm text-slate-500 mt-1">All plans are billed monthly. Prices shown in USD + Local Currency.</p>
              </div>
              <button onClick={() => setIsPricingModalOpen(false)} className="p-2 hover:bg-slate-100 rounded-full transition-colors"><X className="w-6 h-6 text-slate-500" /></button>
            </div>
            
            <div className="p-6 sm:p-8 grid grid-cols-1 md:grid-cols-3 lg:grid-cols-5 gap-4">
              {PLANS.map(plan => {
                const isCurrent = plan.id === currentPlanId;
                return (
                  <div key={plan.id} className={`bg-white rounded-2xl border-2 p-5 flex flex-col relative transition-all ${isCurrent ? "border-sky-500 shadow-md" : "border-slate-200 hover:border-slate-300"}`}>
                    {isCurrent && <span className="absolute -top-3 left-1/2 -translate-x-1/2 bg-sky-500 text-white text-[10px] font-bold px-3 py-1 rounded-full uppercase">Current</span>}
                    
                    <h3 className="text-lg font-bold text-slate-900 mt-2">{plan.name}</h3>
                    <div className="my-4">
                      <span className="text-2xl font-extrabold text-slate-900">${plan.priceUSD}</span>
                      <span className="text-sm text-slate-500">/mo</span>
                      {company.country === "PK" && <p className="text-xs text-slate-400 font-medium mt-1">≈ Rs {(plan.priceUSD * 280).toFixed(0)}</p>}
                    </div>
                    
                    <ul className="flex-1 space-y-3 mb-6 text-sm">
                      {plan.features.map((f, i) => (
                        <li key={i} className="flex items-start gap-2 text-slate-600">
                          <CheckCircle className="w-4 h-4 text-emerald-500 shrink-0 mt-0.5" /> <span>{f}</span>
                        </li>
                      ))}
                    </ul>
                    
                    <button 
                      onClick={() => handleSelectPlanClick(plan.id)} 
                      disabled={isCurrent}
                      className={`w-full py-2.5 rounded-xl font-bold text-sm transition-all ${
                        isCurrent ? "bg-sky-50 text-sky-600 cursor-default" : "bg-slate-900 hover:bg-slate-800 text-white shadow-sm"
                      }`}
                    >
                      {isCurrent ? "Active" : "Select Plan"}
                    </button>
                  </div>
                )
              })}
            </div>
            <div className="p-6 bg-white border-t border-slate-200 text-center text-sm text-slate-500">
              Need a custom plan? <a href="#" className="text-sky-600 font-bold">Contact Sales</a>
            </div>
          </div>
        </div>
      )}

      {/* PAYMENT / CHECKOUT MODAL */}
      {isPaymentModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm animate-in fade-in">
          <div className="bg-white rounded-2xl shadow-xl w-full max-w-md overflow-hidden animate-in zoom-in-95">
            <div className="flex items-center justify-between p-5 border-b border-slate-200">
              <h3 className="text-lg font-bold text-slate-900">
                {planForCheckout ? "Checkout" : "Update Payment Method"}
              </h3>
              <button onClick={() => setIsPaymentModalOpen(false)} className="p-1.5 hover:bg-slate-100 rounded-lg"><X className="w-5 h-5 text-slate-500" /></button>
            </div>
            
            {planForCheckout && checkoutPlan && (
              <div className="bg-sky-50 p-4 border-b border-sky-100 flex justify-between items-center">
                <div>
                  <p className="text-xs font-bold text-sky-600 uppercase tracking-wider mb-0.5">Selected Plan</p>
                  <p className="text-sm font-bold text-slate-800">{checkoutPlan.name} Plan (Monthly)</p>
                </div>
                <p className="text-lg font-extrabold text-sky-700">${checkoutPlan.priceUSD}</p>
              </div>
            )}

            <form onSubmit={planForCheckout ? (e) => { e.preventDefault(); executePlanChange(planForCheckout); } : handleUpdateCard} className="p-5 space-y-4">
              <div><label className="block text-sm font-semibold text-slate-700 mb-1.5">Cardholder Name</label><input type="text" placeholder="John Doe" required className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:ring-2 focus:ring-sky-500 outline-none" /></div>
              <div><label className="block text-sm font-semibold text-slate-700 mb-1.5">Card Number</label><div className="relative"><CreditCard className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 text-slate-400" /><input type="text" placeholder="0000 0000 0000 0000" required className="w-full pl-10 pr-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:ring-2 focus:ring-sky-500 outline-none" /></div></div>
              <div className="grid grid-cols-2 gap-4">
                <div><label className="block text-sm font-semibold text-slate-700 mb-1.5">Expiry</label><input type="text" placeholder="12/28" required className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:ring-2 focus:ring-sky-500 outline-none" /></div>
                <div><label className="block text-sm font-semibold text-slate-700 mb-1.5">CVC</label><input type="text" placeholder="123" required className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:ring-2 focus:ring-sky-500 outline-none" /></div>
              </div>
              <div className="pt-4 border-t border-slate-100 flex justify-end gap-3 mt-2">
                <button type="button" onClick={() => setIsPaymentModalOpen(false)} className="px-5 py-2.5 bg-slate-100 hover:bg-slate-200 text-slate-700 font-bold text-sm rounded-xl">Cancel</button>
                <button type="submit" disabled={isProcessingPayment} className="px-5 py-2.5 bg-sky-600 hover:bg-sky-700 text-white font-bold text-sm rounded-xl flex items-center gap-2">
                  {isProcessingPayment ? <><Loader2 className="w-4 h-4 animate-spin" /> Processing...</> : planForCheckout ? `Pay $${checkoutPlan?.priceUSD} & Upgrade` : "Save Card"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* INVITE MODAL (Simplified) */}
      {isInviteModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm">
          <div className="bg-white rounded-2xl p-6 w-full max-w-md">
            <h3 className="text-lg font-bold mb-4">Invite Team Member</h3>
            <form onSubmit={handleInviteMember} className="space-y-4">
              <input type="text" placeholder="Full Name" value={inviteData.name} onChange={(e) => setInviteData({...inviteData, name: e.target.value})} className="w-full px-4 py-2 border rounded-xl" required />
              <input type="email" placeholder="Email Address" value={inviteData.email} onChange={(e) => setInviteData({...inviteData, email: e.target.value})} className="w-full px-4 py-2 border rounded-xl" required />
              <div className="flex justify-end gap-2 mt-4">
                <button type="button" onClick={() => setIsInviteModalOpen(false)} className="px-4 py-2 bg-slate-100 rounded-xl font-bold">Cancel</button>
                <button type="submit" disabled={isInviting} className="px-4 py-2 bg-sky-600 text-white rounded-xl font-bold">{isInviting ? "Sending..." : "Send"}</button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* TOAST */}
      {toast && (
        <div className={`fixed bottom-6 right-6 flex items-center gap-3 px-5 py-4 rounded-xl shadow-lg border animate-in slide-in-from-bottom-5 z-[60] ${toast.type === "success" ? "bg-emerald-50 border-emerald-200 text-emerald-800" : "bg-rose-50 border-rose-200 text-rose-800"}`}>
          {toast.type === "success" ? <CheckCircle2 className="w-5 h-5 text-emerald-600" /> : <AlertTriangle className="w-5 h-5 text-rose-600" />}
          <p className="text-sm font-bold">{toast.message}</p>
        </div>
      )}
    </div>
  );
}
