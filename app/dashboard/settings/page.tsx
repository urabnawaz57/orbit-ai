"use client";

import React, { useState, useEffect, useRef } from "react";
import { Building2, CreditCard, X, CheckCircle2, AlertTriangle, Loader2, UploadCloud, Copy, Wallet, Landmark, ShieldAlert } from "lucide-react";
import { useUser } from "@/context/UserContext";

type TabKey = "company" | "billing";

interface CompanyData { name: string; registration: string; address: string; country: string; }
interface ToastState { message: string; type: "success" | "error"; }

const ALL_COUNTRIES = [
  { code: "AF", name: "Afghanistan" }, { code: "AL", name: "Albania" }, { code: "DZ", name: "Algeria" },
  { code: "AR", name: "Argentina" }, { code: "AU", name: "Australia" }, { code: "AT", name: "Austria" },
  { code: "BD", name: "Bangladesh" }, { code: "BE", name: "Belgium" }, { code: "BR", name: "Brazil" },
  { code: "CA", name: "Canada" }, { code: "CN", name: "China" }, { code: "DK", name: "Denmark" },
  { code: "EG", name: "Egypt" }, { code: "FR", name: "France" }, { code: "DE", name: "Germany" },
  { code: "IN", name: "India" }, { code: "ID", name: "Indonesia" }, { code: "IR", name: "Iran" },
  { code: "IT", name: "Italy" }, { code: "JP", name: "Japan" }, { code: "MY", name: "Malaysia" },
  { code: "NL", name: "Netherlands" }, { code: "NZ", name: "New Zealand" }, { code: "NG", name: "Nigeria" },
  { code: "PK", name: "Pakistan" }, { code: "PH", name: "Philippines" }, { code: "QA", name: "Qatar" },
  { code: "RU", name: "Russia" }, { code: "SA", name: "Saudi Arabia" }, { code: "SG", name: "Singapore" },
  { code: "ZA", name: "South Africa" }, { code: "KR", name: "South Korea" }, { code: "ES", name: "Spain" },
  { code: "LK", name: "Sri Lanka" }, { code: "SE", name: "Sweden" }, { code: "CH", name: "Switzerland" },
  { code: "TR", name: "Turkey" }, { code: "AE", name: "United Arab Emirates" }, { code: "GB", name: "United Kingdom" },
  { code: "US", name: "United States" }, { code: "VN", name: "Vietnam" }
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
  const [activeTab, setActiveTab] = useState<TabKey>("billing");
  
  const [company, setCompany] = useState<CompanyData>({ name: "", registration: "", address: "", country: "PK" });
  
  const [isPricingModalOpen, setIsPricingModalOpen] = useState(false);
  const [isPaymentModalOpen, setIsPaymentModalOpen] = useState(false);
  
  const [selectedPlanForPayment, setSelectedPlanForPayment] = useState<any>(null);
  const [paymentMethod, setPaymentMethod] = useState<"Meezan" | "JazzCash" | "">("");
  const [transactionId, setTransactionId] = useState("");
  const [screenshotBase64, setScreenshotBase64] = useState<string>("");
  const [isSubmittingProof, setIsSubmittingProof] = useState(false);
  const [hasPendingPayment, setHasPendingPayment] = useState(false);

  const [scansUsed, setScansUsed] = useState(0);
  const [cycleEndDate, setCycleEndDate] = useState<string>("");
  const [isExpired, setIsExpired] = useState(false);
  
  const [isSaving, setIsSaving] = useState(false);
  const [toast, setToast] = useState<ToastState | null>(null);

  useEffect(() => {
    const savedCompany = localStorage.getItem("orbit_company_profile");
    if (savedCompany) { try { setCompany(JSON.parse(savedCompany)); } catch (e) {} } 
    else { setCompany({ name: user.name + "'s Company", registration: "", address: "", country: "PK" }); }

    const savedScans = parseInt(localStorage.getItem("orbit_scans") || "0", 10);
    const savedDate = localStorage.getItem("orbit_cycle_end");
    const now = new Date();
    if (savedDate && new Date(savedDate) < now) setIsExpired(true);
    
    setScansUsed(savedScans);
    setCycleEndDate(savedDate ? new Date(savedDate).toLocaleDateString() : "N/A");

    const pending = JSON.parse(localStorage.getItem("orbit_pending_payments") || "[]");
    if (pending.length > 0) setHasPendingPayment(true);
  }, [user.name]);

  useEffect(() => { if (toast) { const t = setTimeout(() => setToast(null), 3000); return () => clearTimeout(t); } }, [toast]);

  const currentPlanId = user.plan || "free";
  const currentPlan = PLANS.find(p => p.id === currentPlanId) || PLANS[0];
  const currency = CURRENCY_RATES[company.country] || CURRENCY_RATES.US;
  const isLimitReached = scansUsed >= currentPlan.scans || isExpired;

  const formatPrice = (usdPrice: number, billing: string) => {
    const localPrice = usdPrice * currency.rate;
    const suffix = billing === "yearly" ? "/yr" : "/mo";
    if (company.country === "PK") return `$${usdPrice} <span class="text-[10px] sm:text-xs text-white/50 font-normal">(Rs ${localPrice.toFixed(0)}${suffix})</span>`;
    return `${currency.symbol}${localPrice.toFixed(0)}${suffix}`;
  };

  const handleSaveCompany = async (e: React.FormEvent) => {
    e.preventDefault(); setIsSaving(true);
    await new Promise((r) => setTimeout(r, 800));
    localStorage.setItem("orbit_company_profile", JSON.stringify(company));
    setIsSaving(false); setToast({ message: "Company profile saved.", type: "success" });
  };

  const handleSelectPlanClick = (plan: any) => {
    if (plan.id === currentPlanId) return;
    if (plan.priceUSD === 0) { executePlanChange(plan); } 
    else {
      setSelectedPlanForPayment(plan);
      setPaymentMethod(""); setTransactionId(""); setScreenshotBase64("");
      setIsPaymentModalOpen(true);
    }
  };

  const executePlanChange = (plan: any) => {
    const newEndDate = new Date();
    if (plan.billing === "yearly") newEndDate.setDate(newEndDate.getDate() + 365);
    else newEndDate.setDate(newEndDate.getDate() + 30);

    localStorage.setItem("orbit_scans", "0");
    localStorage.setItem("orbit_cycle_end", newEndDate.toISOString());
    updateUser({ plan: plan.id });
    setScansUsed(0); setCycleEndDate(newEndDate.toLocaleDateString()); setIsExpired(false);
    setIsPricingModalOpen(false); setIsPaymentModalOpen(false);
    setToast({ message: `Activated ${plan.name} Plan!`, type: "success" });
  };

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onloadend = () => setScreenshotBase64(reader.result as string);
    reader.readAsDataURL(file);
  };

  const handleSubmitPayment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!transactionId || !screenshotBase64 || !paymentMethod) {
      setToast({ message: "Please select method, enter TID and upload screenshot.", type: "error" });
      return;
    }
    setIsSubmittingProof(true);
    await new Promise(r => setTimeout(r, 1500));

    const newPayment = {
      id: Date.now().toString(), user: user.name, planId: selectedPlanForPayment.id,
      planName: selectedPlanForPayment.name, amountUSD: selectedPlanForPayment.priceUSD,
      method: paymentMethod, transactionId: transactionId, screenshotBase64: screenshotBase64,
      status: "Pending", date: new Date().toISOString()
    };

    const existingPayments = JSON.parse(localStorage.getItem("orbit_pending_payments") || "[]");
    localStorage.setItem("orbit_pending_payments", JSON.stringify([...existingPayments, newPayment]));

    setIsSubmittingProof(false); setIsPaymentModalOpen(false); setHasPendingPayment(true);
    setToast({ message: "Payment submitted for review!", type: "success" });
  };

  const copyToClipboard = (text: string) => { navigator.clipboard.writeText(text); setToast({ message: "Copied!", type: "success" }); };

  const TABS: { key: TabKey; label: string; icon: React.ElementType }[] = [
    { key: "company", label: "Company Profile", icon: Building2 },
    { key: "billing", label: "Billing & Plan", icon: CreditCard },
  ];

  return (
    <div className="p-4 sm:p-8 max-w-7xl mx-auto space-y-6 sm:space-y-8 animate-in fade-in duration-500">
      <div>
        <h1 className="text-xl sm:text-2xl font-extrabold text-slate-900 tracking-tight">Settings</h1>
        <p className="text-xs sm:text-sm text-slate-500 mt-1">Manage your workspace and billing.</p>
      </div>

      <div className="flex flex-col lg:grid lg:grid-cols-4 gap-4 sm:gap-8">
        
        {/* Mobile Tabs (Horizontal) / Desktop Tabs (Vertical) */}
        <div className="flex lg:flex-col overflow-x-auto lg:space-y-2 gap-2 pb-2 lg:pb-0 border-b lg:border-b-0 border-slate-200">
          {TABS.map((tab) => (
            <button key={tab.key} onClick={() => setActiveTab(tab.key)} className={`flex-shrink-0 flex items-center gap-2 sm:gap-3 px-3 py-2 sm:px-4 sm:py-3 text-xs sm:text-sm rounded-xl transition-all text-left font-medium ${activeTab === tab.key ? "bg-white border border-slate-200 text-sky-600 font-bold shadow-sm" : "bg-transparent hover:bg-slate-100 text-slate-600"}`}>
              <tab.icon className={`w-3.5 h-3.5 sm:w-4 sm:h-4 ${activeTab === tab.key ? "text-sky-600" : "text-slate-400"}`} /> {tab.label}
            </button>
          ))}
        </div>

        <div className="lg:col-span-3 space-y-4 sm:space-y-6">
          
          {activeTab === "billing" && (
            <div className="space-y-4 sm:space-y-6">
              {hasPendingPayment && (
                <div className="bg-amber-50 border border-amber-200 rounded-xl p-3 sm:p-4 flex items-start gap-2 sm:gap-3 animate-in fade-in">
                  <AlertTriangle className="w-4 h-4 sm:w-5 sm:h-5 text-amber-600 shrink-0 mt-0.5" />
                  <div>
                    <h4 className="text-xs sm:text-sm font-bold text-amber-800">Payment Pending Approval</h4>
                    <p className="text-[10px] sm:text-sm text-amber-700 mt-1">Payment proof submitted. Admin will approve it shortly.</p>
                  </div>
                </div>
              )}

              <div className={`rounded-2xl p-4 sm:p-8 text-white flex flex-col sm:flex-row sm:items-center justify-between gap-4 sm:gap-6 shadow-md ${isExpired || isLimitReached ? "bg-gradient-to-br from-rose-600 to-red-700" : "bg-gradient-to-br from-slate-900 to-slate-800"}`}>
                <div>
                  <div className="flex items-center gap-2 mb-2">
                    {isExpired ? (<span className="px-2 py-0.5 sm:px-2.5 sm:py-1 bg-black/30 text-rose-200 text-[10px] font-bold uppercase rounded-lg">Expired</span>) : (<span className="px-2 py-0.5 sm:px-2.5 sm:py-1 bg-white/20 text-white text-[10px] font-bold uppercase rounded-lg border border-white/30">Active</span>)}
                  </div>
                  <h4 className="text-xl sm:text-3xl font-extrabold capitalize">{currentPlan.name} Plan</h4>
                  <p className="text-[10px] sm:text-sm text-white/80 mt-1 sm:mt-2">{currentPlan.features.join(" · ")}</p>
                </div>
                <div className="flex flex-col items-start sm:items-end gap-2 sm:gap-3">
                  <p className="text-xl sm:text-3xl font-bold" dangerouslySetInnerHTML={{ __html: formatPrice(currentPlan.priceUSD, currentPlan.billing) }} />
                  <button onClick={() => setIsPricingModalOpen(true)} className="px-4 py-2 sm:px-6 sm:py-2.5 bg-white text-slate-900 font-bold text-xs sm:text-sm rounded-xl hover:bg-slate-100 transition-colors shadow-sm">Upgrade</button>
                </div>
              </div>

              <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4 sm:p-6">
                <div className="flex justify-between items-center mb-4 sm:mb-6">
                  <h3 className="text-sm sm:text-lg font-bold text-slate-900">Usage & Limits</h3>
                  <p className={`text-[10px] sm:text-xs font-semibold px-2 sm:px-3 py-1 rounded-lg ${isExpired ? "bg-rose-50 text-rose-600" : "bg-slate-100 text-slate-500"}`}>
                    {isExpired ? "Expired" : `Ends ${cycleEndDate}`}
                  </p>
                </div>
                <div>
                  <div className="flex justify-between items-end mb-2">
                    <p className="text-xs sm:text-sm font-bold text-slate-800">Document Scans</p>
                    <p className="text-xs sm:text-sm text-slate-700"><span className={`font-bold ${isExpired || isLimitReached ? "text-rose-600" : "text-sky-600"}`}>{scansUsed}</span> / {currentPlan.scans}</p>
                  </div>
                  <div className="w-full bg-slate-100 rounded-full h-2 sm:h-3">
                    <div className={`h-2 sm:h-3 rounded-full transition-all duration-500 ${isExpired || isLimitReached ? "bg-rose-500" : "bg-sky-500"}`} style={{ width: `${Math.min((scansUsed / currentPlan.scans) * 100, 100)}%` }}></div>
                  </div>
                </div>
              </div>
            </div>
          )}

          {activeTab === "company" && (
             <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4 sm:p-8">
               <h3 className="text-sm sm:text-lg font-bold text-slate-900 mb-4 sm:mb-6">Company Profile</h3>
               <form onSubmit={handleSaveCompany} className="space-y-4 sm:space-y-5">
                 <div><label className="block text-xs sm:text-sm font-semibold text-slate-700 mb-1">Company Name</label><input type="text" value={company.name} onChange={(e) => setCompany({...company, name: e.target.value})} className="w-full px-3 py-2 sm:px-4 sm:py-2.5 border border-slate-300 rounded-xl text-xs sm:text-sm outline-none focus:ring-2 focus:ring-sky-500" /></div>
                 <div><label className="block text-xs sm:text-sm font-semibold text-slate-700 mb-1">Registration Number</label><input type="text" value={company.registration} onChange={(e) => setCompany({...company, registration: e.target.value})} className="w-full px-3 py-2 sm:px-4 sm:py-2.5 border border-slate-300 rounded-xl text-xs sm:text-sm outline-none focus:ring-2 focus:ring-sky-500" /></div>
                 <div><label className="block text-xs sm:text-sm font-semibold text-slate-700 mb-1">Country</label><select value={company.country} onChange={(e) => setCompany({...company, country: e.target.value})} className="w-full px-3 py-2 sm:px-4 sm:py-2.5 border border-slate-300 rounded-xl text-xs sm:text-sm outline-none focus:ring-2 focus:ring-sky-500">{ALL_COUNTRIES.map(c => (<option key={c.code} value={c.code}>{c.name}</option>))}</select></div>
                 <div className="flex justify-end pt-3 sm:pt-4 border-t border-slate-100"><button type="submit" disabled={isSaving} className="px-4 py-2 sm:px-6 sm:py-2.5 bg-sky-600 text-white font-bold text-xs sm:text-sm rounded-xl">{isSaving ? "Saving..." : "Save Changes"}</button></div>
               </form>
             </div>
          )}
        </div>
      </div>

      {/* PRICING MODAL (Horizontal scroll on mobile) */}
      {isPricingModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-2 sm:p-4 bg-slate-900/60 backdrop-blur-sm animate-in fade-in">
          <div className="bg-slate-50 rounded-2xl sm:rounded-3xl shadow-2xl w-full max-w-6xl max-h-[90vh] overflow-y-auto animate-in zoom-in-95">
            <div className="p-4 sm:p-6 border-b border-slate-200 flex justify-between items-center bg-white sticky top-0 z-10">
              <div>
                <h2 className="text-lg sm:text-2xl font-extrabold text-slate-900">Choose Plan</h2>
                <p className="text-[10px] sm:text-sm text-slate-500 mt-0.5">Plans calculated at <strong>$0.29 per scan</strong>.</p>
              </div>
              <button onClick={() => setIsPricingModalOpen(false)} className="p-1.5 sm:p-2 hover:bg-slate-100 rounded-full"><X className="w-5 h-5 sm:w-6 sm:h-6 text-slate-500" /></button>
            </div>
            
            <div className="p-4 sm:p-8 flex overflow-x-auto snap-x snap-mandatory sm:grid sm:grid-cols-2 lg:grid-cols-5 gap-3 sm:gap-4 pb-6 sm:pb-8">
              {PLANS.map(plan => {
                const isCurrent = plan.id === currentPlanId && !isExpired;
                const isAnnual = plan.billing === "yearly";
                return (
                  <div key={plan.id} className={`min-w-[240px] sm:min-w-0 snap-center bg-white rounded-2xl border-2 p-4 sm:p-5 flex flex-col relative transition-all ${isCurrent ? "border-sky-500 shadow-md" : isAnnual ? "border-indigo-400" : "border-slate-200"}`}>
                    {isCurrent && <span className="absolute -top-2.5 left-1/2 -translate-x-1/2 bg-sky-500 text-white text-[9px] sm:text-[10px] font-bold px-2.5 py-0.5 sm:py-1 rounded-full uppercase">Current</span>}
                    {isAnnual && !isCurrent && <span className="absolute -top-2.5 left-1/2 -translate-x-1/2 bg-indigo-500 text-white text-[9px] sm:text-[10px] font-bold px-2.5 py-0.5 sm:py-1 rounded-full uppercase whitespace-nowrap">Save 2 Mo</span>}
                    
                    <h3 className="text-sm sm:text-lg font-bold text-slate-900 mt-1 sm:mt-2">{plan.name}</h3>
                    <div className="my-2 sm:my-4">
                      <span className="text-xl sm:text-2xl font-extrabold text-slate-900">${plan.priceUSD}</span>
                      <span className="text-[10px] sm:text-sm text-slate-500">{isAnnual ? "/yr" : "/mo"}</span>
                    </div>
                    
                    <ul className="flex-1 space-y-2 sm:space-y-3 mb-4 sm:mb-6 text-[10px] sm:text-sm">
                      {plan.features.map((f, i) => (<li key={i} className="flex items-start gap-1.5 sm:gap-2 text-slate-600"><CheckCircle2 className="w-3 h-3 sm:w-4 sm:h-4 text-emerald-500 shrink-0 mt-0.5" /> <span>{f}</span></li>))}
                    </ul>
                    
                    <button onClick={() => handleSelectPlanClick(plan)} disabled={isCurrent} className={`w-full py-2 sm:py-2.5 rounded-xl font-bold text-xs sm:text-sm transition-all ${isCurrent ? "bg-sky-50 text-sky-600 cursor-default" : isAnnual ? "bg-indigo-600 text-white" : "bg-slate-900 text-white"}`}>
                      {isCurrent ? "Active" : "Select"}
                    </button>
                  </div>
                )
              })}
            </div>
          </div>
        </div>
      )}

      {/* CHECKOUT MODAL (Scrollable) */}
      {isPaymentModalOpen && selectedPlanForPayment && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-2 sm:p-4 bg-slate-900/60 backdrop-blur-sm animate-in fade-in">
          <div className="bg-white rounded-2xl shadow-xl w-full max-w-md max-h-[95vh] overflow-y-auto animate-in zoom-in-95">
            <div className="flex items-center justify-between p-3 sm:p-5 border-b border-slate-200 bg-slate-50 sticky top-0 z-10">
              <div className="flex items-center gap-2 sm:gap-3">
                 <button onClick={() => setIsPaymentModalOpen(false)} className="p-1.5 hover:bg-slate-200 rounded-lg"><X className="w-4 h-4 sm:w-5 sm:h-5 text-slate-500" /></button>
                 <h3 className="text-sm sm:text-lg font-bold text-slate-900">Checkout</h3>
              </div>
              <div className="text-xs sm:text-sm font-bold text-sky-600 bg-sky-50 px-2 sm:px-3 py-1 rounded-full">${selectedPlanForPayment.priceUSD}</div>
            </div>

            <div className="p-3 sm:p-5 space-y-4 sm:space-y-6">
              <div>
                <div className="flex items-center gap-2 mb-2 sm:mb-3"><span className="w-5 h-5 sm:w-6 sm:h-6 rounded-full bg-sky-100 text-sky-600 font-bold flex items-center justify-center text-[10px] sm:text-xs">1</span><h4 className="text-xs sm:text-sm font-bold text-slate-800">Payment Method</h4></div>
                <div className="grid grid-cols-2 gap-2 sm:gap-3">
                  <button onClick={() => setPaymentMethod("Meezan")} className={`py-2 sm:py-3 rounded-xl border-2 font-bold text-[10px] sm:text-sm transition-all flex flex-col items-center gap-1 sm:gap-1.5 ${paymentMethod === "Meezan" ? "border-purple-600 bg-purple-50 text-purple-700" : "border-slate-200 text-slate-600"}`}><Landmark className="w-4 h-4 sm:w-5 sm:h-5" /> Meezan Bank</button>
                  <button onClick={() => setPaymentMethod("JazzCash")} className={`py-2 sm:py-3 rounded-xl border-2 font-bold text-[10px] sm:text-sm transition-all flex flex-col items-center gap-1 sm:gap-1.5 ${paymentMethod === "JazzCash" ? "border-rose-600 bg-rose-50 text-rose-700" : "border-slate-200 text-slate-600"}`}><Wallet className="w-4 h-4 sm:w-5 sm:h-5" /> JazzCash</button>
                </div>
              </div>

              {paymentMethod && (
                <div className="animate-in slide-in-from-top-2 fade-in space-y-4 sm:space-y-5">
                  <div className="bg-slate-900 rounded-xl p-3 sm:p-4 text-white">
                    <p className="text-[9px] sm:text-xs text-slate-400 mb-2 sm:mb-3 uppercase font-bold">Account Details</p>
                    {paymentMethod === "Meezan" ? (
                      <div className="space-y-2">
                        <div className="flex justify-between items-center bg-white/5 p-1.5 sm:p-2 rounded-lg"><div><p className="text-[8px] sm:text-[10px] text-slate-400">Title</p><p className="text-[10px] sm:text-sm font-bold">MUHAMMAD UMAIR</p></div></div>
                        <div className="flex justify-between items-center bg-white/5 p-1.5 sm:p-2 rounded-lg"><div><p className="text-[8px] sm:text-[10px] text-slate-400">Account No</p><p className="text-[10px] sm:text-sm font-mono font-bold">00300115734838</p></div><button type="button" onClick={() => copyToClipboard("00300115734838")} className="p-1.5 sm:p-2 text-sky-400"><Copy className="w-3 h-3 sm:w-4 sm:h-4" /></button></div>
                      </div>
                    ) : (
                      <div className="space-y-2">
                        <div className="flex justify-between items-center bg-white/5 p-1.5 sm:p-2 rounded-lg"><div><p className="text-[8px] sm:text-[10px] text-slate-400">Title</p><p className="text-[10px] sm:text-sm font-bold">MUHAMMAD UMAIR</p></div></div>
                        <div className="flex justify-between items-center bg-white/5 p-1.5 sm:p-2 rounded-lg"><div><p className="text-[8px] sm:text-[10px] text-slate-400">Number</p><p className="text-[10px] sm:text-sm font-mono font-bold">03716912498</p></div><button type="button" onClick={() => copyToClipboard("03716912498")} className="p-1.5 sm:p-2 text-sky-400"><Copy className="w-3 h-3 sm:w-4 sm:h-4" /></button></div>
                      </div>
                    )}
                    <div className="flex justify-between items-center mt-3 pt-3 border-t border-slate-700"><p className="text-[10px] sm:text-sm font-semibold text-slate-300">Total</p><p className="text-base sm:text-xl font-bold text-amber-400">PKR {(selectedPlanForPayment.priceUSD * currency.rate).toFixed(0)}</p></div>
                  </div>

                  <div>
                    <div className="flex items-center gap-2 mb-2 sm:mb-3"><span className="w-5 h-5 sm:w-6 sm:h-6 rounded-full bg-sky-100 text-sky-600 font-bold flex items-center justify-center text-[10px] sm:text-xs">2</span><h4 className="text-xs sm:text-sm font-bold text-slate-800">Verify Payment</h4></div>
                    <form onSubmit={handleSubmitPayment} className="space-y-3 sm:space-y-4">
                      <div><label className="block text-[10px] sm:text-xs font-bold text-slate-600 mb-1">Transaction ID (TID)</label><input type="text" value={transactionId} onChange={(e) => setTransactionId(e.target.value)} placeholder="TID" required className="w-full px-3 py-2 sm:px-4 sm:py-2.5 border-2 border-slate-200 rounded-xl text-xs sm:text-sm focus:border-sky-500 outline-none" /></div>
                      <div>
                        <label className="block text-[10px] sm:text-xs font-bold text-slate-600 mb-1">Screenshot</label>
                        <div className="border-2 border-dashed border-slate-300 rounded-xl p-3 sm:p-4 text-center relative cursor-pointer">
                          <input type="file" accept="image/*" onChange={handleFileUpload} className="absolute inset-0 w-full h-full opacity-0 cursor-pointer" required={!screenshotBase64} />
                          {screenshotBase64 ? (<div className="flex items-center justify-center gap-1.5 text-emerald-600 font-bold text-[10px] sm:text-sm"><CheckCircle2 className="w-4 h-4 sm:w-5 sm:h-5" /> Attached</div>) : (<div className="flex flex-col items-center text-slate-500"><UploadCloud className="w-5 h-5 sm:w-6 sm:h-6 mb-1 text-slate-400" /><span className="text-[10px] sm:text-sm font-semibold">Upload</span></div>)}
                        </div>
                      </div>
                      <button type="submit" disabled={isSubmittingProof || !transactionId || !screenshotBase64} className="w-full py-2.5 sm:py-3 bg-sky-600 disabled:bg-slate-300 text-white font-bold rounded-xl text-xs sm:text-sm flex justify-center items-center gap-2">{isSubmittingProof ? <><Loader2 className="w-4 h-4 animate-spin" /> Submitting...</> : "Submit for Approval"}</button>
                    </form>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {toast && (
        <div className={`fixed bottom-4 right-4 sm:bottom-6 sm:right-6 flex items-center gap-2 sm:gap-3 px-3 py-2 sm:px-5 sm:py-4 rounded-xl shadow-lg border animate-in slide-in-from-bottom-5 z-[60] ${toast.type === "success" ? "bg-emerald-50 border-emerald-200 text-emerald-800" : "bg-rose-50 border-rose-200 text-rose-800"}`}>
          {toast.type === "success" ? <CheckCircle2 className="w-4 h-4 sm:w-5 sm:h-5 text-emerald-600" /> : <AlertTriangle className="w-4 h-4 sm:w-5 sm:h-5 text-rose-600" />}
          <p className="text-[10px] sm:text-sm font-bold">{toast.message}</p>
        </div>
      )}
    </div>
  );
}
