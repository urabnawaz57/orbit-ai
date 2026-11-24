"use client";

import React, { useState, useEffect } from "react";
import { Building2, User, Bell, Save, Loader2 } from "lucide-react";
import Link from "next/link";
import { useUser } from "@/context/UserContext";

type TabKey = "company" | "account" | "notifications";

const ALL_COUNTRIES = [
  { code: "PK", name: "Pakistan" }, { code: "US", name: "United States" }, { code: "GB", name: "United Kingdom" },
  { code: "AE", name: "United Arab Emirates" }, { code: "SA", name: "Saudi Arabia" }, { code: "IN", name: "India" },
  { code: "CN", name: "China" }, { code: "DE", name: "Germany" }, { code: "FR", name: "France" }
];

export default function SettingsPage() {
  const { user } = useUser();
  const [activeTab, setActiveTab] = useState<TabKey>("company");
  const [company, setCompany] = useState({ name: "", registration: "", address: "", country: "PK" });
  const [isSaving, setIsSaving] = useState(false);
  const [toast, setToast] = useState<any>(null);

  useEffect(() => {
    const savedCompany = localStorage.getItem("orbit_company_profile");
    if (savedCompany) { try { setCompany(JSON.parse(savedCompany)); } catch (e) {} } 
    else { setCompany({ name: user.name + "'s Company", registration: "", address: "", country: "PK" }); }
  }, [user.name]);

  useEffect(() => { if (toast) { const t = setTimeout(() => setToast(null), 3000); return () => clearTimeout(t); } }, [toast]);

  const handleSaveCompany = async (e: React.FormEvent) => {
    e.preventDefault(); setIsSaving(true);
    await new Promise((r) => setTimeout(r, 800));
    localStorage.setItem("orbit_company_profile", JSON.stringify(company));
    setIsSaving(false); setToast({ message: "Company profile saved.", type: "success" });
  };

  return (
    <div className="p-4 sm:p-8 max-w-7xl mx-auto space-y-6 sm:space-y-8 animate-in fade-in">
      <div>
        <h1 className="text-2xl font-extrabold text-slate-900">Settings</h1>
        <p className="text-sm text-slate-500 mt-1">Manage your company profile, personal account, and preferences.</p>
      </div>

      <div className="flex flex-col lg:grid lg:grid-cols-4 gap-4 sm:gap-8">
        <div className="flex lg:flex-col overflow-x-auto lg:space-y-2 gap-2 pb-2 lg:pb-0 border-b lg:border-b-0">
          <button onClick={() => setActiveTab("company")} className={`flex-shrink-0 flex items-center gap-2 px-4 py-2.5 text-sm rounded-xl ${activeTab === "company" ? "bg-white border text-sky-600 font-bold shadow-sm" : "text-slate-600"}`}><Building2 className="w-4 h-4" /> Company Profile</button>
          <button onClick={() => setActiveTab("account")} className={`flex-shrink-0 flex items-center gap-2 px-4 py-2.5 text-sm rounded-xl ${activeTab === "account" ? "bg-white border text-sky-600 font-bold shadow-sm" : "text-slate-600"}`}><User className="w-4 h-4" /> Account Settings</button>
          <button onClick={() => setActiveTab("notifications")} className={`flex-shrink-0 flex items-center gap-2 px-4 py-2.5 text-sm rounded-xl ${activeTab === "notifications" ? "bg-white border text-sky-600 font-bold shadow-sm" : "text-slate-600"}`}><Bell className="w-4 h-4" /> Notifications</button>
        </div>

        <div className="lg:col-span-3 space-y-6">
          
          {activeTab === "company" && (
             <div className="bg-white rounded-2xl border shadow-sm p-6 sm:p-8">
               <h3 className="text-lg font-bold text-slate-900 mb-6">Company Profile</h3>
               <form onSubmit={handleSaveCompany} className="space-y-5">
                 <div><label className="block text-sm font-semibold mb-1.5">Company Name</label><input type="text" value={company.name} onChange={(e) => setCompany({...company, name: e.target.value})} required className="w-full px-4 py-2.5 border rounded-xl outline-none focus:ring-2 focus:ring-sky-500" /></div>
                 <div><label className="block text-sm font-semibold mb-1.5">Registration Number (NTN / VAT)</label><input type="text" value={company.registration} onChange={(e) => setCompany({...company, registration: e.target.value})} className="w-full px-4 py-2.5 border rounded-xl outline-none focus:ring-2 focus:ring-sky-500" /></div>
                 <div><label className="block text-sm font-semibold mb-1.5">Registered Address</label><input type="text" value={company.address} onChange={(e) => setCompany({...company, address: e.target.value})} className="w-full px-4 py-2.5 border rounded-xl outline-none focus:ring-2 focus:ring-sky-500" /></div>
                 <div><label className="block text-sm font-semibold mb-1.5">Country</label><select value={company.country} onChange={(e) => setCompany({...company, country: e.target.value})} className="w-full px-4 py-2.5 border rounded-xl bg-white outline-none focus:ring-2 focus:ring-sky-500">{ALL_COUNTRIES.map(c => <option key={c.code} value={c.code}>{c.name}</option>)}</select></div>
                 <div className="flex justify-end pt-4 border-t"><button type="submit" disabled={isSaving} className="px-6 py-2.5 bg-sky-600 hover:bg-sky-700 text-white rounded-xl font-bold flex items-center gap-2">{isSaving ? <><Loader2 className="w-4 h-4 animate-spin" /> Saving...</> : <><Save className="w-4 h-4" /> Save Changes</>}</button></div>
               </form>
             </div>
          )}

          {activeTab === "account" && (
             <div className="bg-white rounded-2xl border shadow-sm p-6 sm:p-8 text-center">
               <User className="w-12 h-12 text-slate-400 mx-auto mb-4" />
               <h3 className="text-lg font-bold text-slate-900 mb-2">Personal Account Settings</h3>
               <p className="text-sm text-slate-500 mb-6 max-w-md mx-auto">Update your personal profile, change your name, upload an avatar, and manage your security settings.</p>
               <Link href="/profile" className="inline-block px-6 py-2.5 bg-slate-900 hover:bg-slate-800 text-white rounded-xl font-bold">Go to Profile Page</Link>
             </div>
          )}

          {activeTab === "notifications" && (
             <div className="bg-white rounded-2xl border shadow-sm p-6 sm:p-8 space-y-6">
               <div>
                 <h3 className="text-lg font-bold text-slate-900 mb-1">Notification Preferences</h3>
                 <p className="text-sm text-slate-500">Choose what updates you want to receive.</p>
               </div>
               <div className="space-y-4">
                  <label className="flex items-center justify-between p-4 border rounded-xl cursor-pointer hover:bg-slate-50">
                    <div><p className="font-bold text-slate-800">Email Alerts</p><p className="text-xs text-slate-500">Receive emails when a document fails compliance.</p></div>
                    <input type="checkbox" defaultChecked className="w-5 h-5 accent-sky-600 rounded" />
                  </label>
                  <label className="flex items-center justify-between p-4 border rounded-xl cursor-pointer hover:bg-slate-50">
                    <div><p className="font-bold text-slate-800">Weekly Reports</p><p className="text-xs text-slate-500">Get a summary of your document scans every Monday.</p></div>
                    <input type="checkbox" className="w-5 h-5 accent-sky-600 rounded" />
                  </label>
               </div>
             </div>
          )}

        </div>
      </div>

      {toast && <div className={`fixed bottom-6 right-6 px-5 py-4 rounded-xl shadow-lg border ${toast.type === "success" ? "bg-emerald-50 border-emerald-200 text-emerald-800" : "bg-rose-50 border-rose-200 text-rose-800"}`}><p className="text-sm font-bold">{toast.message}</p></div>}
    </div>
  );
}
