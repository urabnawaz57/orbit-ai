"use client";

import React, { useState, useEffect } from "react";
import { Building2, CreditCard, X, CheckCircle2, AlertTriangle, Loader2, UploadCloud, Copy, Wallet, Landmark, ShieldAlert, Check } from "lucide-react";
import { useUser } from "@/context/UserContext";

type TabKey = "company" | "billing";

const ALL_COUNTRIES = [
  { code: "PK", name: "Pakistan" }, { code: "US", name: "United States" }, { code: "GB", name: "United Kingdom" },
  { code: "AE", name: "United Arab Emirates" }, { code: "SA", name: "Saudi Arabia" }, { code: "IN", name: "India" },
  { code: "CN", name: "China" }, { code: "DE", name: "Germany" }, { code: "FR", name: "France" }
];

const PLANS = [
  { id: "free", name: "Starter", priceUSD: 0, scans: 10, billing: "monthly", features: ["10 Scans/mo", "Basic Compliance", "$0.29/extra scan"] },
  { id: "basic", name: "Basic", priceUSD: 29, scans: 100, billing: "monthly", features: ["100 Scans/mo", "UCP 600 Rules", "$0.29/extra scan"] },
  { id: "pro", name: "Pro", priceUSD: 87, scans: 300, billing: "monthly", features: ["300 Scans/mo", "Priority Support", "$0.29/extra scan"] },
  { id: "business", name: "Business", priceUSD: 290, scans: 1000, billing: "monthly", features: ["1000 Scans/mo", "Advanced Analytics", "$0.29/extra scan"] },
  { id: "annual_pro", name: "Pro Annual", priceUSD: 870, scans: 3600, billing: "yearly", features: ["3600 Scans/Yr", "2 Months FREE", "$0.29/extra scan"] },
];

const CURRENCY_RATES: Record<string, { symbol: string, rate: number }> = {
  PK: { symbol: "Rs ", rate: 280 }, US: { symbol: "$", rate: 1 }, GB: { symbol: "£", rate: 0.79 }, 
  AE: { symbol: "AED ", rate: 3.67 }, SA: { symbol: "SAR ", rate: 3.75 }, IN: { symbol: "₹", rate: 83 },
  EU: { symbol: "€", rate: 0.92 }, CN: { symbol: "¥", rate: 7.23 }, CA: { symbol: "C$", rate: 1.36 }
};

export default function SettingsPage() {
  const { user, updateUser } = useUser();
  const [activeTab, setActiveTab] = useState<TabKey>("company");
  
  const [company, setCompany] = useState({ name: "", registration: "", address: "", country: "PK" });
  
  const [isPricingModalOpen, setIsPricingModalOpen] = useState(false);
  const [isPaymentModalOpen, setIsPaymentModalOpen] = useState(false);
  
  const [selectedPlanForPayment, setSelectedPlanForPayment] = useState<any>(null);
  const [paymentMethod, setPaymentMethod] = useState<"Meezan" | "JazzCash" | "">("");
  const [transactionId, setTransactionId] = useState("");
  const [screenshotBase64, setScreenshotBase64] = useState<string>("");
  const [isSubmittingProof, setIsSubmittingProof] = useState(false);
  const [hasPendingPayment, setHasPendingPayment] = useState(false);
  const [pendingPlanName, setPendingPlanName] = useState("");

  const [scansUsed, setScansUsed] = useState(0);
  const [cycleEndDate, setCycleEndDate] = useState<string>("");
  const [isExpired, setIsExpired] = useState(false);
  
  const [isSaving, setIsSaving] = useState(false);
  const [toast, setToast] = useState<any>(null);

  useEffect(() => {
    const savedCompany = localStorage.getItem("orbit_company_profile");
    if (savedCompany) { try { setCompany(JSON.parse(savedCompany)); } catch (e) {} } 
    else { setCompany({ name: user.name + "'s Company", registration: "", address: "", country: "PK" }); }

    const savedScans = parseInt(localStorage.getItem("orbit_scans") || "0", 10);
    const savedDate = localStorage.getItem("orbit_cycle_end");
    if (savedDate && new Date(savedDate) < new Date()) setIsExpired(true);
    setScansUsed(savedScans);
    setCycleEndDate(savedDate ? new Date(savedDate).toLocaleDateString() : "N/A");
    
    const pending = JSON.parse(localStorage.getItem("orbit_pending_payments") || "[]");
    if (pending.length > 0) {
      setHasPendingPayment(true);
      setPendingPlanName(pending[pending.length - 1].planName); // Get the latest pending plan
    }
  }, [user.name]);

  useEffect(() => { if (toast) { const t = setTimeout(() => setToast(null), 3000); return () => clearTimeout(t); } }, [toast]);

  // FORCE LOGOUT / RESET PLAN FOR TESTING (You can remove this later)
  const resetMyPlan = () => {
    updateUser({ plan: "free" });
    localStorage.setItem("orbit_scans", "0");
    localStorage.removeItem("orbit_cycle_end");
    localStorage.removeItem("orbit_pending_payments");
    setScansUsed(0);
    setHasPendingPayment(false);
    setToast({ message: "Plan reset to Free for testing.", type: "success" });
  };

  const currentPlanId = user.plan || "free";
  const currentPlan = PLANS.find(p => p.id === currentPlanId) || PLANS[0];
  const currency = CURRENCY_RATES[company.country] || CURRENCY_RATES.US;
  const isLimitReached = scansUsed >= currentPlan.scans || isExpired;

  const formatPrice = (usdPrice: number, billing: string) => {
    const localPrice = usdPrice * currency.rate;
    const suffix = billing === "yearly" ? "/yr" : "/mo";
    if (company.country === "PK") return `$${usdPrice} <span class="text-xs text-white/50 font-normal">(Rs ${localPrice.toFixed(0)}${suffix})</span>`;
    return `${currency.symbol}${localPrice.toFixed(0)}${suffix}`;
  };

  const handleSaveCompany = async (e: React.FormEvent) => {
    e.preventDefault(); setIsSaving(true);
    await new Promise((r) => setTimeout(r, 800));
    localStorage.setItem("orbit_company_profile", JSON.stringify(company));
    setIsSaving(false); setToast({ message: "Company profile saved.", type: "success" });
  };

  // ---> CRITICAL FIX: DO NOT UPDATE USER PLAN HERE <---
  const handleSelectPlanClick = (plan: any) => {
    if (plan.id === currentPlanId) return;
    
    if (plan.priceUSD === 0) {
      // Free plan applies instantly
      updateUser({ plan: plan.id }); 
      localStorage.setItem("orbit_scans", "0"); setScansUsed(0);
      setToast({ message: `Switched to ${plan.name}`, type: "success" });
      setIsPricingModalOpen(false);
    } else {
      // Paid plan: ONLY open modal. Do not change plan yet.
      setSelectedPlanForPayment(plan); setPaymentMethod(""); setTransactionId(""); setScreenshotBase64("");
      setIsPaymentModalOpen(true);
    }
  };

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]; if (!file) return;
    const reader = new FileReader(); reader.onloadend = () => setScreenshotBase64(reader.result as string); reader.readAsDataURL(file);
  };

  const handleSubmitPayment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!transactionId || !screenshotBase64 || !paymentMethod) { setToast({ message: "Fill all fields", type: "error" }); return; }
    setIsSubmittingProof(true); await new Promise(r => setTimeout(r, 1500));
    
    const newPayment = { id: Date.now().toString(), user: user.name, planId: selectedPlanForPayment.id, planName: selectedPlanForPayment.name, amountUSD: selectedPlanForPayment.priceUSD, method: paymentMethod, transactionId: transactionId, screenshotBase64: screenshotBase64, status: "Pending", date: new Date().toISOString() };
    const existing = JSON.parse(localStorage.getItem("orbit_pending_payments") || "[]");
    localStorage.setItem("orbit_pending_payments", JSON.stringify([...existing, newPayment]));
    
    setIsSubmittingProof(false); setIsPaymentModalOpen(false); setHasPendingPayment(true);
    setPendingPlanName(selectedPlanForPayment.name);
    setToast({ message: "Payment submitted! Admin will review it shortly.", type: "success" });
  };

  const copyToClipboard = (text: string) => { navigator.clipboard.writeText(text); setToast({ message: "Copied!", type: "success" }); };

  // SIMULATION: Admin approval button (Only for testing)
  const simulateAdminApproval = () => {
    const pending = JSON.parse(localStorage.getItem("orbit_pending_payments") || "[]");
    if(pending.length > 0) {
       const latestPlan = pending[pending.length - 1];
       updateUser({ plan: latestPlan.planId });
       localStorage.setItem("orbit_scans", "0"); setScansUsed(0);
       localStorage.removeItem("orbit_pending_payments");
       setHasPendingPayment(false);
       
       const newEndDate = new Date(); newEndDate.setDate(newEndDate.getDate() + 30);
       localStorage.setItem("orbit_cycle_end", newEndDate.toISOString());
       setCycleEndDate(newEndDate.toLocaleDateString());
       
       setToast({ message: "Admin Approved! Plan is now active.", type: "success" });
    }
  };

  return (
    <div className="p-4 sm:p-8 max-w-7xl mx-auto space-y-6 sm:space-y-8 animate-in fade-in">
      <div className="flex justify-between items-center">
        <div><h1 className="text-2xl font-extrabold text-slate-900">Settings</h1><p className="text-sm text-slate-500 mt-1">Manage your workspace and billing.</p></div>
        <button onClick={resetMyPlan} className="text-xs text-rose-500 font-bold border border-rose-200 px-3 py-1.5 rounded-lg hover:bg-rose-50">Reset Plan (Test)</button>
      </div>

      <div className="flex flex-col lg:grid lg:grid-cols-4 gap-4 sm:gap-8">
        <div className="flex lg:flex-col overflow-x-auto lg:space-y-2 gap-2 pb-2 lg:pb-0 border-b lg:border-b-0">
          <button onClick={() => setActiveTab("company")} className={`flex-shrink-0 flex items-center gap-2 px-4 py-2.5 text-sm rounded-xl ${activeTab === "company" ? "bg-white border text-sky-600 font-bold shadow-sm" : "text-slate-600"}`}><Building2 className="w-4 h-4" /> Company Profile</button>
          <button onClick={() => setActiveTab("billing")} className={`flex-shrink-0 flex items-center gap-2 px-4 py-2.5 text-sm rounded-xl ${activeTab === "billing" ? "bg-white border text-sky-600 font-bold shadow-sm" : "text-slate-600"}`}><CreditCard className="w-4 h-4" /> Billing & Plan</button>
        </div>

        <div className="lg:col-span-3 space-y-6">
          {activeTab === "billing" && (
            <div className="space-y-6">
              
              {/* PENDING PAYMENT BANNER */}
              {hasPendingPayment && (
                <div className="bg-amber-50 border border-amber-200 rounded-xl p-5 flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 animate-in fade-in shadow-sm">
                  <div className="flex items-start gap-3">
                    <AlertTriangle className="w-6 h-6 text-amber-600 shrink-0" />
                    <div>
                      <h4 className="text-sm font-bold text-amber-800">Upgrade Pending Approval</h4>
                      <p className="text-xs text-amber-700 mt-1">You requested to upgrade to <strong>{pendingPlanName}</strong>. Our admin is reviewing your payment.</p>
                    </div>
                  </div>
                  {/* THIS BUTTON IS ONLY FOR YOU TO TEST. IN REAL LIFE, ADMIN DOES THIS */}
                  <button onClick={simulateAdminApproval} className="bg-emerald-500 hover:bg-emerald-600 text-white text-xs font-bold px-4 py-2 rounded-lg shadow-sm shrink-0">
                     [Test] Admin Approve
                  </button>
                </div>
              )}

              <div className={`rounded-2xl p-6 sm:p-8 text-white flex flex-col sm:flex-row sm:items-center justify-between gap-6 shadow-md ${isExpired || isLimitReached ? "bg-rose-600" : "bg-slate-900"}`}>
                <div>
                  <div className="flex items-center gap-2 mb-2">{isExpired ? <span className="px-2.5 py-1 bg-black/30 text-rose-200 text-[10px] font-bold uppercase rounded-lg">Expired</span> : <span className="px-2.5 py-1 bg-white/20 text-white text-[10px] font-bold uppercase rounded-lg">Active</span>}</div>
                  <h4 className="text-3xl font-extrabold capitalize">{currentPlan.name} Plan</h4>
                  <p className="text-sm text-white/80 mt-2">{currentPlan.features.join(" · ")}</p>
                </div>
                <div className="flex flex-col items-start sm:items-end gap-3">
                  <p className="text-3xl font-bold" dangerouslySetInnerHTML={{ __html: formatPrice(currentPlan.priceUSD, currentPlan.billing) }} />
                  <button onClick={() => setIsPricingModalOpen(true)} className="px-6 py-2.5 bg-white text-slate-900 font-bold text-sm rounded-xl">Renew / Upgrade</button>
                </div>
              </div>

              <div className="bg-white rounded-2xl border p-6">
                <div className="flex justify-between items-center mb-6"><h3 className="text-lg font-bold text-slate-900">Usage & Limits</h3><p className={`text-xs font-semibold px-3 py-1 rounded-lg ${isExpired ? "bg-rose-50 text-rose-600" : "bg-slate-100"}`}>{isExpired ? "Expired" : `Ends ${cycleEndDate}`}</p></div>
                <div className="flex justify-between items-end mb-2"><p className="text-sm font-bold text-slate-800">Document Scans</p><p className="text-sm text-slate-700"><span className={`font-bold ${isExpired || isLimitReached ? "text-rose-600" : "text-sky-600"}`}>{scansUsed}</span> / {currentPlan.scans}</p></div>
                <div className="w-full bg-slate-100 rounded-full h-3"><div className={`h-3 rounded-full ${isExpired || isLimitReached ? "bg-rose-500" : "bg-sky-500"}`} style={{ width: `${Math.min((scansUsed / currentPlan.scans) * 100, 100)}%` }}></div></div>
              </div>
            </div>
          )}

          {activeTab === "company" && (
             <div className="bg-white rounded-2xl border shadow-sm p-6 sm:p-8">
               <h3 className="text-lg font-bold text-slate-900 mb-6">Company Profile</h3>
               <form onSubmit={handleSaveCompany} className="space-y-5">
                 <div><label className="block text-sm font-semibold mb-1.5">Company Name</label><input type="text" value={company.name} onChange={(e) => setCompany({...company, name: e.target.value})} required className="w-full px-4 py-2.5 border rounded-xl" /></div>
                 <div><label className="block text-sm font-semibold mb-1.5">Registration Number (NTN / VAT)</label><input type="text" value={company.registration} onChange={(e) => setCompany({...company, registration: e.target.value})} className="w-full px-4 py-2.5 border rounded-xl" /></div>
                 <div><label className="block text-sm font-semibold mb-1.5">Registered Address</label><input type="text" value={company.address} onChange={(e) => setCompany({...company, address: e.target.value})} className="w-full px-4 py-2.5 border rounded-xl" /></div>
                 <div><label className="block text-sm font-semibold mb-1.5">Country</label><select value={company.country} onChange={(e) => setCompany({...company, country: e.target.value})} className="w-full px-4 py-2.5 border rounded-xl bg-white">{ALL_COUNTRIES.map(c => <option key={c.code} value={c.code}>{c.name}</option>)}</select></div>
                 <div className="flex justify-end pt-4 border-t"><button type="submit" disabled={isSaving} className="px-6 py-2.5 bg-sky-600 text-white rounded-xl font-bold">{isSaving ? "Saving..." : "Save Changes"}</button></div>
               </form>
             </div>
          )}
        </div>
      </div>

      {/* PRICING MODAL */}
      {isPricingModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm">
          <div className="bg-slate-50 rounded-3xl shadow-2xl w-full max-w-6xl max-h-[90vh] overflow-y-auto">
            <div className="p-6 border-b flex justify-between items-center bg-white sticky top-0 z-10">
              <div><h2 className="text-2xl font-extrabold">Choose Your Plan</h2><p className="text-sm text-slate-500">Calculated at $0.29 per scan.</p></div>
              <button onClick={() => setIsPricingModalOpen(false)} className="p-2 hover:bg-slate-200 rounded-full"><X className="w-6 h-6 text-slate-500" /></button>
            </div>
            <div className="p-4 sm:p-8 grid grid-cols-1 md:grid-cols-3 lg:grid-cols-5 gap-4">
              {PLANS.map(plan => {
                const isCurrent = plan.id === currentPlanId && !isExpired;
                return (
                  <div key={plan.id} className={`bg-white rounded-2xl border-2 p-5 flex flex-col relative ${isCurrent ? "border-sky-500 shadow-md" : "border-slate-200"}`}>
                    {isCurrent && (<span className="absolute -top-3 left-1/2 -translate-x-1/2 bg-sky-500 text-white text-[10px] font-bold px-3 py-1 rounded-full flex items-center gap-1"><Check className="w-3 h-3" /> Current</span>)}
                    <h3 className="text-lg font-bold text-slate-900 mt-2">{plan.name}</h3>
                    <div className="my-4"><span className="text-2xl font-extrabold">${plan.priceUSD}</span><span className="text-sm text-slate-500">{plan.billing === "yearly" ? "/yr" : "/mo"}</span></div>
                    <ul className="flex-1 space-y-3 mb-6 text-sm">{plan.features.map((f, i) => <li key={i} className="flex items-start gap-2 text-slate-600"><CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" /> <span>{f}</span></li>)}</ul>
                    <button onClick={() => handleSelectPlanClick(plan)} disabled={isCurrent} className={`w-full py-2.5 rounded-xl font-bold text-sm flex items-center justify-center gap-2 transition-all ${isCurrent ? "bg-emerald-50 text-emerald-600 border border-emerald-200 cursor-default" : "bg-slate-900 text-white hover:bg-slate-800"}`}>
                      {isCurrent ? <><Check className="w-4 h-4" /> Active</> : "Select Plan"}
                    </button>
                  </div>
                )
              })}
            </div>
          </div>
        </div>
      )}

      {/* CHECKOUT MODAL (Meezan/JazzCash) */}
      {isPaymentModalOpen && selectedPlanForPayment && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm">
          <div className="bg-white rounded-2xl w-full max-w-md max-h-[95vh] overflow-y-auto">
            <div className="flex justify-between items-center p-5 border-b bg-slate-50 sticky top-0 z-10">
              <div className="flex items-center gap-3">
                 <button onClick={() => setIsPaymentModalOpen(false)} className="p-1.5 hover:bg-slate-200 rounded-lg"><X className="w-5 h-5 text-slate-500" /></button>
                 <h3 className="text-lg font-bold">Checkout</h3>
              </div>
              <div className="text-sm font-bold text-sky-600 bg-sky-50 px-3 py-1 rounded-full">${selectedPlanForPayment.priceUSD}</div>
            </div>
            <div className="p-5 space-y-6">
              <div>
                <h4 className="text-sm font-bold mb-3">1. Choose Payment Method</h4>
                <div className="grid grid-cols-2 gap-3">
                  <button onClick={() => setPaymentMethod("Meezan")} className={`py-3 rounded-xl border-2 font-bold text-sm flex flex-col items-center gap-1.5 ${paymentMethod === "Meezan" ? "border-purple-600 bg-purple-50 text-purple-700" : "border-slate-200"}`}><Landmark className="w-5 h-5" /> Meezan</button>
                  <button onClick={() => setPaymentMethod("JazzCash")} className={`py-3 rounded-xl border-2 font-bold text-sm flex flex-col items-center gap-1.5 ${paymentMethod === "JazzCash" ? "border-rose-600 bg-rose-50 text-rose-700" : "border-slate-200"}`}><Wallet className="w-5 h-5" /> JazzCash</button>
                </div>
              </div>
              {paymentMethod && (
                <div className="space-y-5 animate-in slide-in-from-top-2">
                  <div className="bg-slate-900 rounded-xl p-4 text-white">
                    <p className="text-xs text-slate-400 mb-3 uppercase font-bold">Account Details</p>
                    {paymentMethod === "Meezan" ? (
                      <div className="space-y-3">
                         <div className="bg-white/5 p-2 rounded-lg"><p className="text-[10px] text-slate-400">Title</p><p className="text-sm font-bold">MUHAMMAD UMAIR</p></div>
                         <div className="bg-white/5 p-2 rounded-lg flex justify-between"><div><p className="text-[10px] text-slate-400">Account No</p><p className="text-sm font-mono font-bold">00300115734838</p></div><button onClick={() => copyToClipboard("00300115734838")} className="text-sky-400"><Copy className="w-4 h-4" /></button></div>
                      </div>
                    ) : (
                      <div className="space-y-3">
                         <div className="bg-white/5 p-2 rounded-lg"><p className="text-[10px] text-slate-400">Title</p><p className="text-sm font-bold">MUHAMMAD UMAIR</p></div>
                         <div className="bg-white/5 p-2 rounded-lg flex justify-between"><div><p className="text-[10px] text-slate-400">JazzCash Number</p><p className="text-sm font-mono font-bold">03716912498</p></div><button onClick={() => copyToClipboard("03716912498")} className="text-sky-400"><Copy className="w-4 h-4" /></button></div>
                      </div>
                    )}
                    <div className="flex justify-between items-center mt-4 pt-4 border-t border-slate-700"><p className="text-sm font-semibold text-slate-300">Total</p><p className="text-xl font-bold text-amber-400">PKR {(selectedPlanForPayment.priceUSD * currency.rate).toFixed(0)}</p></div>
                  </div>
                  <div>
                    <h4 className="text-sm font-bold mb-3">2. Verify Payment</h4>
                    <form onSubmit={handleSubmitPayment} className="space-y-4">
                      <div><label className="block text-xs font-bold text-slate-600 mb-1">Transaction ID (TID)</label><input type="text" value={transactionId} onChange={(e) => setTransactionId(e.target.value)} required className="w-full px-4 py-2.5 border-2 rounded-xl" /></div>
                      <div><label className="block text-xs font-bold text-slate-600 mb-1">Attach Screenshot</label><div className="border-2 border-dashed rounded-xl p-4 text-center relative cursor-pointer"><input type="file" onChange={handleFileUpload} className="absolute inset-0 w-full h-full opacity-0 cursor-pointer" required={!screenshotBase64} />{screenshotBase64 ? <div className="text-emerald-600 font-bold text-sm"><CheckCircle2 className="w-5 h-5 mx-auto mb-1" /> Attached</div> : <div className="text-slate-500"><UploadCloud className="w-6 h-6 mx-auto mb-1" /><span className="text-sm font-semibold">Upload</span></div>}</div></div>
                      <button type="submit" disabled={isSubmittingProof || !transactionId || !screenshotBase64} className="w-full py-3 bg-sky-600 text-white font-bold rounded-xl disabled:bg-slate-300">{isSubmittingProof ? "Submitting..." : "Submit for Approval"}</button>
                    </form>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {toast && <div className={`fixed bottom-6 right-6 px-5 py-4 rounded-xl shadow-lg border ${toast.type === "success" ? "bg-emerald-50 border-emerald-200 text-emerald-800" : "bg-rose-50 border-rose-200 text-rose-800"}`}><p className="text-sm font-bold">{toast.message}</p></div>}
    </div>
  );
}
