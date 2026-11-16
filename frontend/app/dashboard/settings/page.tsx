"use client";
import React, { useState } from "react";
import { Building2, CreditCard, X, CheckCircle2, Loader2, Wallet, Landmark } from "lucide-react";
import { useUser } from "@/context/UserContext";

export default function SettingsPage() {
  const { user, updateUser } = useUser();
  const [activeTab, setActiveTab] = useState("billing");
  const [company, setCompany] = useState({ name: user.name + " Co", country: "PK" });
  
  const PLANS = [
    { id: "free", name: "Starter", price: 0, scans: 10 },
    { id: "basic", name: "Basic", price: 29, scans: 100 },
    { id: "pro", name: "Pro", price: 87, scans: 300 },
    { id: "business", name: "Business", price: 290, scans: 1000 },
  ];
  const currentPlan = PLANS.find(p => p.id === user.plan) || PLANS[0];

  return (
    <div className="p-4 sm:p-8 max-w-7xl mx-auto space-y-8">
      <h1 className="text-2xl font-extrabold">Settings</h1>
      <div className="flex gap-4 border-b">
        <button onClick={() => setActiveTab("company")} className={`pb-2 font-bold ${activeTab === "company" ? "border-b-2 border-sky-500 text-sky-600" : "text-slate-500"}`}>Company Profile</button>
        <button onClick={() => setActiveTab("billing")} className={`pb-2 font-bold ${activeTab === "billing" ? "border-b-2 border-sky-500 text-sky-600" : "text-slate-500"}`}>Billing</button>
      </div>
      
      {activeTab === "company" && (
        <div className="bg-white p-6 rounded-2xl border shadow-sm space-y-4">
          <div><label className="text-sm font-bold">Company Name</label><input value={company.name} onChange={e => setCompany({...company, name: e.target.value})} className="w-full border p-2 rounded-xl mt-1" /></div>
          <div><label className="text-sm font-bold">Country</label><select value={company.country} onChange={e => setCompany({...company, country: e.target.value})} className="w-full border p-2 rounded-xl mt-1"><option value="PK">Pakistan</option><option value="US">United States</option><option value="UK">United Kingdom</option></select></div>
          <button className="bg-sky-600 text-white px-4 py-2 rounded-xl">Save Changes</button>
        </div>
      )}

      {activeTab === "billing" && (
        <div className="space-y-6">
          <div className="bg-slate-900 text-white p-6 rounded-2xl flex justify-between items-center">
            <div><p className="text-sm text-slate-400">Current Plan</p><h2 className="text-2xl font-bold">{currentPlan.name} - ${currentPlan.price}/mo</h2></div>
            <button className="bg-white text-slate-900 px-4 py-2 rounded-xl font-bold">Manage</button>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            {PLANS.map(p => (
              <div key={p.id} className={`p-4 border rounded-xl ${p.id === user.plan ? "border-sky-500" : ""}`}>
                <h3 className="font-bold">{p.name}</h3>
                <p className="text-2xl font-bold">${p.price}<span className="text-sm text-slate-500">/mo</span></p>
                <p className="text-sm text-slate-500 mb-4">{p.scans} Scans/mo</p>
                <button onClick={() => updateUser({ plan: p.id })} className="w-full bg-slate-100 py-2 rounded-lg font-bold">Select</button>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
