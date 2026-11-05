"use client";

import React, { useState, useEffect, useRef } from "react";
import { Building2, Users, CreditCard, Key, Copy, Trash2, Plus, Save, X, CheckCircle2, AlertTriangle, Loader2, Eye, EyeOff } from "lucide-react";

type TabKey = "company" | "team" | "billing" | "api";
type InviteRole = "Viewer" | "Manager" | "Admin";

interface CompanyData { name: string; registration: string; address: string; country: string; }
interface TeamMember { id: string; name: string; email: string; role: InviteRole; status: "Active" | "Pending" | "Inactive"; }
interface InviteData { name: string; email: string; role: InviteRole; }
interface ToastState { message: string; type: "success" | "error"; }

const INITIAL_COMPANY: CompanyData = {
  name: "Orbit AI Enterprises", registration: "NTN-4567890-1",
  address: "Suite 1200, Business Bay, Tower A, Karachi", country: "PK",
};

const INITIAL_TEAM: TeamMember[] = [
  { id: "1", name: "Umair Khan", email: "admin@orbitai.com", role: "Admin", status: "Active" },
  { id: "2", name: "Sarah Ahmed", email: "sarah@orbitai.com", role: "Manager", status: "Active" },
  { id: "3", name: "Bilal Raza", email: "bilal@orbitai.com", role: "Viewer", status: "Pending" },
];

const INITIAL_API_KEY = "orbit_live_sk_8f3a9c7e2b1d4f6a0c5e9b8d7a2f1c4e";

export default function SettingsPage() {
  const [activeTab, setActiveTab] = useState<TabKey>("company");
  const [company, setCompany] = useState<CompanyData>(INITIAL_COMPANY);
  const [team] = useState<TeamMember[]>(INITIAL_TEAM);
  const [apiKey] = useState<string>(INITIAL_API_KEY);
  const [showApiKey, setShowApiKey] = useState(false);
  const [isInviteModalOpen, setIsInviteModalOpen] = useState(false);
  const [isRevokeModalOpen, setIsRevokeModalOpen] = useState(false);
  const [inviteData, setInviteData] = useState<InviteData>({ name: "", email: "", role: "Viewer" });
  const [isSaving, setIsSaving] = useState(false);
  const [toast, setToast] = useState<ToastState | null>(null);

  const isMounted = useRef(true);
  useEffect(() => { return () => { isMounted.current = false; }; }, []);

  useEffect(() => {
    if (toast) { const t = setTimeout(() => setToast(null), 2500); return () => clearTimeout(t); }
  }, [toast]);

  const handleCompanyChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    const { name, value } = e.target;
    setCompany((prev) => ({ ...prev, [name]: value }));
  };

  const handleSaveCompany = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!company.name.trim() || !company.registration.trim()) {
      setToast({ message: "Company Name and Registration are required.", type: "error" });
      return;
    }
    setIsSaving(true);
    await new Promise((r) => setTimeout(r, 1200));
    if (!isMounted.current) return;
    setIsSaving(false);
    setToast({ message: "Company settings saved successfully.", type: "success" });
  };

  const handleCopyApiKey = async () => {
    try { await navigator.clipboard.writeText(apiKey); setToast({ message: "Copied!", type: "success" }); }
    catch { setToast({ message: "Failed to copy API key.", type: "error" }); }
  };

  const handleConfirmRevoke = () => {
    setIsRevokeModalOpen(false);
    setToast({ message: "API key revoked (simulated).", type: "success" });
  };

  const handleInviteChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    const { name, value } = e.target;
    setInviteData((prev) => ({ ...prev, [name]: value }));
  };

  const handleInviteMember = (e: React.FormEvent) => {
    e.preventDefault();
    console.log("Captured Invite Data:", inviteData);
    setIsInviteModalOpen(false);
    setToast({ message: "Invitation sent successfully.", type: "success" });
    setInviteData({ name: "", email: "", role: "Viewer" });
  };

  const getStatusBadge = (status: TeamMember["status"]) => {
    switch (status) {
      case "Active": return "bg-emerald-50 text-emerald-700 border-emerald-200";
      case "Pending": return "bg-amber-50 text-amber-700 border-amber-200";
      case "Inactive": return "bg-slate-100 text-slate-600 border-slate-200";
    }
  };

  const TABS: { key: TabKey; label: string; icon: React.ElementType }[] = [
    { key: "company", label: "Company Profile", icon: Building2 },
    { key: "team", label: "Team Members", icon: Users },
    { key: "billing", label: "Billing & Plan", icon: CreditCard },
    { key: "api", label: "API Keys", icon: Key },
  ];

  return (
    <div className="p-6 sm:p-8 max-w-7xl mx-auto space-y-8 animate-in fade-in duration-500">
      <div>
        <h1 className="text-2xl font-extrabold text-slate-900 tracking-tight">Settings</h1>
        <p className="text-sm text-slate-500 mt-1">Manage your workspace, team, billing and API access.</p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-4 gap-8">
        <div className="lg:col-span-1 space-y-2">
          {TABS.map((tab) => {
            const isActive = activeTab === tab.key;
            return (
              <button key={tab.key} onClick={() => setActiveTab(tab.key)}
                className={`w-full flex items-center gap-3 px-4 py-3 text-sm rounded-xl transition-all text-left font-medium ${isActive ? "bg-white border border-slate-200 text-sky-600 font-bold shadow-sm" : "bg-transparent hover:bg-slate-100 text-slate-600"}`}>
                <tab.icon className={`w-4 h-4 ${isActive ? "text-sky-600" : "text-slate-400"}`} />
                {tab.label}
              </button>
            );
          })}
        </div>

        <div className="lg:col-span-3 space-y-6">
          {activeTab === "company" && (
            <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 sm:p-8">
              <div className="mb-6">
                <h3 className="text-lg font-bold text-slate-900">Company Profile</h3>
                <p className="text-sm text-slate-500">Your legal company information for customs & compliance.</p>
              </div>
              <form onSubmit={handleSaveCompany} className="space-y-5" noValidate>
                <div>
                  <label className="block text-sm font-semibold text-slate-700 mb-1.5">Company Name</label>
                  <input type="text" name="name" value={company.name} onChange={handleCompanyChange} className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 focus:border-transparent transition-all" />
                </div>
                <div>
                  <label className="block text-sm font-semibold text-slate-700 mb-1.5">Registration Number (NTN / VAT)</label>
                  <input type="text" name="registration" value={company.registration} onChange={handleCompanyChange} className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 focus:border-transparent transition-all" />
                </div>
                <div>
                  <label className="block text-sm font-semibold text-slate-700 mb-1.5">Registered Address</label>
                  <input type="text" name="address" value={company.address} onChange={handleCompanyChange} className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 focus:border-transparent transition-all" />
                </div>
                <div>
                  <label className="block text-sm font-semibold text-slate-700 mb-1.5">Country</label>
                  <select name="country" value={company.country} onChange={handleCompanyChange} className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-sky-500 focus:border-transparent transition-all">
                    <option value="PK">Pakistan</option>
                    <option value="US">United States</option>
                    <option value="EU">European Union</option>
                    <option value="UK">United Kingdom</option>
                    <option value="GCC">GCC</option>
                    <option value="CN">China</option>
                  </select>
                </div>
                <div className="flex justify-end pt-4 border-t border-slate-100">
                  <button type="submit" disabled={isSaving} className="flex items-center gap-2 px-6 py-2.5 bg-sky-600 hover:bg-sky-700 disabled:bg-sky-400 disabled:cursor-not-allowed text-white font-bold text-sm rounded-xl transition-colors shadow-sm">
                    {isSaving ? (<><Loader2 className="w-4 h-4 animate-spin" /> Saving...</>) : (<><Save className="w-4 h-4" /> Save Changes</>)}
                  </button>
                </div>
              </form>
            </div>
          )}

          {activeTab === "team" && (
            <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
              <div className="p-6 sm:p-8 flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-slate-100">
                <div>
                  <h3 className="text-lg font-bold text-slate-900">Team Members</h3>
                  <p className="text-sm text-slate-500">Manage who has access to your workspace.</p>
                </div>
                <button onClick={() => setIsInviteModalOpen(true)} className="flex items-center gap-2 px-4 py-2.5 bg-sky-600 hover:bg-sky-700 text-white font-bold text-sm rounded-xl transition-colors shadow-sm">
                  <Plus className="w-4 h-4" /> Invite Member
                </button>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm whitespace-nowrap">
                  <thead className="bg-slate-50 border-b border-slate-200 text-slate-500">
                    <tr><th className="px-6 py-4 font-semibold">Name</th><th className="px-6 py-4 font-semibold">Email</th><th className="px-6 py-4 font-semibold">Role</th><th className="px-6 py-4 font-semibold">Status</th></tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {team.length === 0 ? (
                      <tr><td colSpan={4} className="px-6 py-12 text-center text-slate-400 text-sm">No team members yet.</td></tr>
                    ) : (
                      team.map((member) => (
                        <tr key={member.id} className="hover:bg-slate-50/50 transition-colors">
                          <td className="px-6 py-4 font-semibold text-slate-800">{member.name}</td>
                          <td className="px-6 py-4 text-slate-600">{member.email}</td>
                          <td className="px-6 py-4 text-slate-600">{member.role}</td>
                          <td className="px-6 py-4"><span className={`inline-flex items-center px-2.5 py-1 rounded-full text-xs font-bold border ${getStatusBadge(member.status)}`}>{member.status}</span></td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {activeTab === "billing" && (
            <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 sm:p-8 space-y-6">
              <div>
                <h3 className="text-lg font-bold text-slate-900">Billing & Plan</h3>
                <p className="text-sm text-slate-500">Manage your subscription and billing information.</p>
              </div>
              <div className="bg-gradient-to-br from-slate-900 to-slate-800 rounded-2xl p-6 text-white flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div>
                  <p className="text-xs font-bold uppercase tracking-wider text-white/60 mb-1">Current Plan</p>
                  <h4 className="text-2xl font-extrabold">Enterprise Plan</h4>
                  <p className="text-sm text-white/70 mt-1">Unlimited scans · Priority support · API access</p>
                </div>
                <button className="px-5 py-2.5 bg-white text-slate-900 font-bold text-sm rounded-xl hover:bg-slate-100 transition-colors shadow-sm">Manage Subscription</button>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="border border-slate-200 rounded-xl p-5">
                  <p className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-1">Next Billing Date</p>
                  <p className="text-lg font-bold text-slate-800">December 1, 2026</p>
                </div>
                <div className="border border-slate-200 rounded-xl p-5">
                  <p className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-1">Billing Cycle</p>
                  <p className="text-lg font-bold text-slate-800">Monthly</p>
                </div>
              </div>
            </div>
          )}

          {activeTab === "api" && (
            <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 sm:p-8 space-y-6">
              <div>
                <h3 className="text-lg font-bold text-slate-900">API Keys</h3>
                <p className="text-sm text-slate-500">Integrate Orbit AI into your own systems.</p>
              </div>
              <div className="bg-amber-50 border border-amber-200 rounded-xl p-4 flex items-start gap-3">
                <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
                <div>
                  <p className="text-sm font-bold text-amber-800">Keep your API key secret.</p>
                  <p className="text-xs text-amber-700 mt-0.5">Do not share this key in public repositories or client-side code.</p>
                </div>
              </div>
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1.5">Live Secret Key</label>
                <div className="flex flex-col sm:flex-row gap-2">
                  <div className="flex-1 flex items-center gap-2 px-4 py-2.5 border border-slate-300 rounded-xl bg-slate-50 font-mono text-xs sm:text-sm text-slate-700 overflow-hidden">
                    <span className="truncate">{showApiKey ? apiKey : "orbit_live_sk_••••••••••••••••••••••••••••••••"}</span>
                  </div>
                  <div className="flex gap-2">
                    <button onClick={() => setShowApiKey((s) => !s)} aria-label={showApiKey ? "Hide API key" : "Show API key"} className="p-2.5 border border-slate-300 rounded-xl hover:bg-slate-100 transition-colors">
                      {showApiKey ? <EyeOff className="w-4 h-4 text-slate-600" /> : <Eye className="w-4 h-4 text-slate-600" />}
                    </button>
                    <button onClick={handleCopyApiKey} className="flex items-center gap-2 px-4 py-2.5 bg-slate-900 hover:bg-slate-800 text-white font-bold text-sm rounded-xl transition-colors">
                      <Copy className="w-4 h-4" /> Copy
                    </button>
                    <button onClick={() => setIsRevokeModalOpen(true)} className="flex items-center gap-2 px-4 py-2.5 bg-rose-50 hover:bg-rose-100 text-rose-600 font-bold text-sm rounded-xl border border-rose-200 transition-colors">
                      <Trash2 className="w-4 h-4" /> Revoke
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>

      {isInviteModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm animate-in fade-in">
          <div className="bg-white rounded-2xl shadow-xl w-full max-w-md overflow-hidden animate-in zoom-in-95">
            <div className="flex items-center justify-between p-5 border-b border-slate-200">
              <h3 className="text-lg font-bold text-slate-900">Invite Team Member</h3>
              <button onClick={() => setIsInviteModalOpen(false)} className="p-1.5 hover:bg-slate-100 rounded-lg transition-colors" aria-label="Close">
                <X className="w-5 h-5 text-slate-500" />
              </button>
            </div>
            <form onSubmit={handleInviteMember} className="p-5 space-y-4">
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1.5">Full Name</label>
                <input type="text" name="name" value={inviteData.name} onChange={handleInviteChange} placeholder="Jane Doe" required className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 focus:border-transparent transition-all" />
              </div>
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1.5">Email Address</label>
                <input type="email" name="email" value={inviteData.email} onChange={handleInviteChange} placeholder="jane@company.com" required className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 focus:border-transparent transition-all" />
              </div>
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1.5">Role</label>
                <select name="role" value={inviteData.role} onChange={handleInviteChange} className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-sky-500 focus:border-transparent transition-all">
                  <option value="Viewer">Viewer</option>
                  <option value="Manager">Manager</option>
                  <option value="Admin">Admin</option>
                </select>
              </div>
              <div className="flex justify-end gap-3 pt-2">
                <button type="button" onClick={() => setIsInviteModalOpen(false)} className="px-5 py-2.5 bg-slate-100 hover:bg-slate-200 text-slate-700 font-bold text-sm rounded-xl transition-colors">Cancel</button>
                <button type="submit" className="px-5 py-2.5 bg-sky-600 hover:bg-sky-700 text-white font-bold text-sm rounded-xl transition-colors shadow-sm">Send Invite</button>
              </div>
            </form>
          </div>
        </div>
      )}

      {isRevokeModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm animate-in fade-in">
          <div className="bg-white rounded-2xl shadow-xl w-full max-w-md overflow-hidden animate-in zoom-in-95">
            <div className="p-6 text-center">
              <div className="mx-auto w-12 h-12 rounded-full bg-rose-100 text-rose-600 flex items-center justify-center mb-4">
                <AlertTriangle className="w-6 h-6" />
              </div>
              <h3 className="text-lg font-bold text-slate-900 mb-2">Revoke API Key?</h3>
              <p className="text-sm text-slate-500 mb-6">Are you sure you want to revoke this API key? Any integrations using this key will immediately stop working. This action cannot be undone.</p>
              <div className="flex justify-center gap-3">
                <button onClick={() => setIsRevokeModalOpen(false)} className="px-5 py-2.5 bg-slate-100 hover:bg-slate-200 text-slate-700 font-bold text-sm rounded-xl transition-colors">Cancel</button>
                <button onClick={handleConfirmRevoke} className="px-5 py-2.5 bg-rose-600 hover:bg-rose-700 text-white font-bold text-sm rounded-xl transition-colors shadow-sm">Yes, Revoke</button>
              </div>
            </div>
          </div>
        </div>
      )}

      {toast && (
        <div className={`fixed bottom-6 right-6 flex items-center gap-3 px-5 py-4 rounded-xl shadow-lg border animate-in slide-in-from-bottom-5 z-[60] ${toast.type === "success" ? "bg-emerald-50 border-emerald-200 text-emerald-800" : "bg-rose-50 border-rose-200 text-rose-800"}`}>
          {toast.type === "success" ? <CheckCircle2 className="w-5 h-5 text-emerald-600" /> : <AlertTriangle className="w-5 h-5 text-rose-600" />}
          <p className="text-sm font-bold">{toast.message}</p>
        </div>
      )}
    </div>
  );
}
