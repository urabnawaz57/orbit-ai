"use client";

import React, { useState, useEffect } from "react";
import { Building2, CreditCard, X, CheckCircle2, AlertTriangle, Loader2, UploadCloud, Copy, Wallet, Landmark, Bell, ShieldAlert } from "lucide-react";
import { useUser } from "@/context/UserContext";

type TabKey = "company" | "billing" | "notifications";

const ALL_COUNTRIES = [
  { code: "PK", name: "Pakistan" }, { code: "US", name: "United States" }, { code: "GB", name: "United Kingdom" },
  { code: "AE", name: "United Arab Emirates" }, { code: "SA", name: "Saudi Arabia" }, { code: "IN", name: "India" },
  { code: "CN", name: "China" }, { code: "DE", name: "Germany" }, { code: "FR", name: "France" }
];

const PLANS = [
  { id: "free", name: "Starter", priceUSD: 0, scans: 10, billing: "monthly", features: ["10 Scans/mo", "Basic Compliance"] },
  { id: "basic", name: "Basic", priceUSD: 29, scans: 100, billing: "monthly", features: ["100 Scans/mo", "UCP 600 Rules"] },
  { id: "pro", name: "Pro", priceUSD: 87, scans: 300, billing: "monthly", features: ["300 Scans/mo", "Priority Support"] },
  { id: "business", name: "Business", priceUSD: 290, scans: 1000, billing: "monthly", features: ["1000 Scans/mo", "Advanced Analytics"] },
];

const CURRENCY_RATES: Record<string, { symbol: string, rate: number }> = {
  PK: { symbol: "Rs ", rate: 280 }, US: { symbol: "$", rate: 1 }, GB: { symbol: "£", rate: 0.79 }, AE: { symbol: "AED ", rate: 3.67 }, SA: { symbol: "SAR ", rate: 3.75 }, IN: { symbol: "₹", rate: 83 }, EU: { symbol: "€", rate: 0.92 }, CN: { symbol: "¥", rate: 7.23 }
};

export default function SettingsPage() {
  const { user, updateUser } = useUser();
  const [activeTab, setActiveTab] = useState<TabKey>("company");
  
  const [company, setCompany] = useState({ name: "", registration: "", address: "", country: "PK" });
  const [isPaymentModalOpen, setIsPaymentModalOpen] = useState(false);
  const [selectedPlan, setSelectedPlan] = useState<any>(null);
  
  const [scansUsed, setScansUsed] = useState(0);
  const [cycleEndDate, setCycleEndDate] = useState<string>("");
  const [isExpired, setIsExpired] = useState(false);
  const [toast, setToast] = useState<any>(null);

  useEffect(() => {
    const savedCompany = localStorage.getItem("orbit_company_profile");
    if (savedCompany) { setCompany(JSON.parse(savedCompany)); } 
    else { setCompany({ name: user.name + "'s Company", registration: "", address: "", country: "PK" }); }
    const savedScans = parseInt(localStorage.getItem("orbit_scans") || "0", 10);
    const savedDate = localStorage.getItem("orbit_cycle_end");
    if (savedDate && new Date(savedDate) < new Date()) setIsExpired(true);
    setScansUsed(savedScans);
    setCycleEndDate(savedDate ? new Date(savedDate).toLocaleDateString() : "N/A");
  }, [user.name]);

  useEffect(() => { if (toast) { const t = setTimeout(() => setToast(null), 3000); return () => clearTimeout(t); } }, [toast]);

  const currentPlanId = user.plan || "free";
  const currentPlan = PLANS.find(p => p.id === currentPlanId) || PLANS[0];
  const currency = CURRENCY_RATES[company.country] || CURRENCY_RATES.US;
  const isLimitReached = scansUsed >= currentPlan.scans || isExpired;

  const handleSaveCompany = (e: React.FormEvent) => { e.preventDefault(); localStorage.setItem("orbit_company_profile", JSON.stringify(company)); setToast({ message: "Company settings saved!", type: "success" }); };
  const handleSelectPlanClick = (plan: any) => { if (plan.id === currentPlanId) return; updateUser({ plan: plan.id }); if (plan.priceUSD === 0) { localStorage.setItem("orbit_scans", "0"); setScansUsed(0); setToast({ message: `Switched to ${plan.name}`, type: "success" }); } else { setSelectedPlan(plan); setIsPaymentModalOpen(true); } };
  const copyToClipboard = (text: string) => { navigator.clipboard.writeText(text); setToast({ message: "Copied!", type: "success" }); };

  const TABS: { key: TabKey; label: string; icon: React.ElementType }[] = [
    { key: "company", label: "Company Profile", icon: Building2 },
    { key: "billing", label: "Billing & Plan", icon: CreditCard },
    { key: "notifications", label: "Notifications", icon: Bell },
  ];

  return (
    <div className="p-4 sm:p-8 max-w-7xl mx-auto space-y-6 sm:space-y-8 animate-in fade-in">
      <div><h1 className="text-2xl font-extrabold text-slate-900">Settings</h1><p className="text-sm text-slate-500 mt-1">Manage your workspace and billing.</p></div>

      <div className="flex flex-col lg:grid lg:grid-cols-4 gap-4 sm:gap-8">
        <div className="flex lg:flex-col overflow-x-auto lg:space-y-2 gap-2 pb-2 lg:pb-0 border-b lg:border-b-0">
          {TABS.map((tab) => (
            <button key={tab.key} onClick={() => setActiveTab(tab.key)} className={`flex-shrink-0 flex items-center gap-2 px-4 py-2.5 text-sm rounded-xl transition-all ${activeTab === tab.key ? "bg-white border text-sky-600 font-bold shadow-sm" : "text-slate-600 hover:bg-slate-100"}`}>
              <tab.icon className="w-4 h-4" /> {tab.label}
            </button>
          ))}
        </div>

        <div className="lg:col-span-3">
          {activeTab === "billing" && (
            <div className="space-y-6">
              <div className={`rounded-2xl p-6 text-white flex justify-between items-center ${isLimitReached ? "bg-rose-600" : "bg-slate-900"}`}>
                <div><h4 className="text-2xl font-bold">{currentPlan.name} Plan</h4><p className="text-sm opacity-80 mt-1">{currentPlan.features.join(" · ")}</p></div>
                <button onClick={() => setActiveTab("billing")} className="px-4 py-2 bg-white text-slate-900 font-bold rounded-xl">Upgrade</button>
              </div>
              <div className="bg-white p-6 rounded-2xl border shadow-sm">
                <h3 className="font-bold mb-4">Usage & Limits</h3>
                <div className="flex justify-between text-sm mb-1"><span>Document Scans</span><span className="font-bold">{scansUsed} / {currentPlan.scans}</span></div>
                <div className="w-full bg-slate-100 rounded-full h-2"><div className={`h-2 rounded-full ${isLimitReached ? "bg-rose-500" : "bg-sky-500"}`} style={{ width: `${Math.min((scansUsed / currentPlan.scans) * 100, 100)}%` }}></div></div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                {PLANS.map(p => (
                  <div key={p.id} className={`bg-white p-5 rounded-2xl border-2 ${p.id === currentPlanId ? "border-sky-500" : "border-slate-200"}`}>
                    <h3 className="font-bold">{p.name}</h3><p className="text-2xl font-extrabold my-2">${p.priceUSD}</p>
                    <button onClick={() => handleSelectPlanClick(p)} className={`w-full py-2 rounded-xl font-bold text-sm ${p.id === currentPlanId ? "bg-sky-50 text-sky-600" : "bg-slate-900 text-white"}`}>{p.id === currentPlanId ? "Active" : "Select"}</button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {activeTab === "company" && (
            <div className="bg-white p-6 sm:p-8 rounded-2xl border shadow-sm">
              <h3 className="text-lg font-bold mb-6">Company Profile</h3>
              <form onSubmit={handleSaveCompany} className="space-y-5">
                <div><label className="block text-sm font-semibold mb-1">Company Name</label><input type="text" value={company.name} onChange={(e) => setCompany({...company, name: e.target.value})} className="w-full border p-2.5 rounded-xl outline-none focus:ring-2 focus:ring-sky-500" /></div>
                <div><label className="block text-sm font-semibold mb-1">Registration Number</label><input type="text" value={company.registration} onChange={(e) => setCompany({...company, registration: e.target.value})} className="w-full border p-2.5 rounded-xl outline-none focus:ring-2 focus:ring-sky-500" /></div>
                <div><label className="block text-sm font-semibold mb-1">Address</label><input type="text" value={company.address} onChange={(e) => setCompany({...company, address: e.target.value})} className="w-full border p-2.5 rounded-xl outline-none focus:ring-2 focus:ring-sky-500" /></div>
                <div><label className="block text-sm font-semibold mb-1">Country</label><select value={company.country} onChange={(e) => setCompany({...company, country: e.target.value})} className="w-full border p-2.5 rounded-xl bg-white outline-none">{ALL_COUNTRIES.map(c => <option key={c.code} value={c.code}>{c.name}</option>)}</select></div>
                <div className="flex justify-end pt-4 border-t"><button type="submit" className="px-6 py-2.5 bg-sky-600 text-white rounded-xl font-bold">Save Changes</button></div>
              </form>
            </div>
          )}

          {activeTab === "notifications" && (
            <div className="bg-white p-6 sm:p-8 rounded-2xl border shadow-sm space-y-6">
              <h3 className="text-lg font-bold">Notification Preferences</h3>
              <div className="flex items-center justify-between border-b pb-4"><div><p className="font-bold">Email Alerts</p><p className="text-sm text-slate-500">Receive email for compliance failures.</p></div><input type="checkbox" defaultChecked className="w-5 h-5 accent-sky-600" /></div>
              <div className="flex items-center justify-between border-b pb-4"><div><p className="font-bold">Weekly Reports</p><p className="text-sm text-slate-500">Get a summary of scans every Monday.</p></div><input type="checkbox" className="w-5 h-5 accent-sky-600" /></div>
            </div>
          )}
        </div>
      </div>
      {toast && <div className="fixed bottom-6 right-6 bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-3 rounded-xl font-bold">{toast.message}</div>}
    </div>
  );
}
