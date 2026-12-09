"use client";
import React, { useState, useEffect, useRef } from "react";
import { User as UserIcon, Shield, Camera, Save, Loader2, CheckCircle2, AlertCircle, Lock } from "lucide-react";
import { useUser } from "@/context/UserContext";
import { createBrowserClient } from "@supabase/ssr";
export default function ProfilePage() {
  const { user, saveProfile, uploadAvatar } = useUser();
  const [tab, setTab] = useState<"profile" | "security">("profile");
  const [first, setFirst] = useState(""); const [last, setLast] = useState("");
  const [company, setCompany] = useState(""); const [phone, setPhone] = useState("");
  const [saving, setSaving] = useState(false); const [uploading, setUploading] = useState(false);
  const [toast, setToast] = useState<any>(null);
  const [pw, setPw] = useState(""); const [pw2, setPw2] = useState(""); const [pwBusy, setPwBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const parts = (user.name || "").trim().split(/\s+/);
    setFirst(parts[0] || ""); setLast(parts.slice(1).join(" "));
    setCompany(user.company || ""); setPhone(user.phone || "");
  }, [user.name, user.company, user.phone]);
  useEffect(() => { if (toast) { const t = setTimeout(() => setToast(null), 3000); return () => clearTimeout(t); } }, [toast]);
  const onSave = async () => {
    setSaving(true);
    try { await saveProfile({ name: (first + " " + last).trim(), company, phone }); setToast({ type: "success", message: "Profile updated successfully." }); }
    catch (e: any) { setToast({ type: "error", message: e.message }); }
    setSaving(false);
  };
  const onAvatar = async (e: any) => {
    const f = e.target.files?.[0]; if (!f) return;
    setUploading(true);
    try { await uploadAvatar(f); setToast({ type: "success", message: "Avatar updated successfully." }); }
    catch (err: any) { setToast({ type: "error", message: err.message }); }
    setUploading(false); e.target.value = "";
  };
  const onPassword = async () => {
    if (pw.length < 8) { setToast({ type: "error", message: "Password must be at least 8 characters." }); return; }
    if (pw !== pw2) { setToast({ type: "error", message: "Passwords do not match." }); return; }
    setPwBusy(true);
    try {
      const client = createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
      const { error } = await client.auth.updateUser({ password: pw });
      if (error) throw error;
      setPw(""); setPw2(""); setToast({ type: "success", message: "Password changed successfully." });
    } catch (e: any) { setToast({ type: "error", message: e.message }); }
    setPwBusy(false);
  };
  const inp = "w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm outline-none focus:border-sky-500 focus:ring-2 focus:ring-sky-100 transition-all";
  const lbl = "block text-xs font-bold text-slate-600 mb-1.5";
  return (
    <div className="p-4 sm:p-8 max-w-5xl mx-auto space-y-6 animate-in fade-in">
      <div>
        <h1 className="text-2xl font-extrabold text-slate-900">Account Settings</h1>
        <p className="text-sm text-slate-500 mt-1">Manage your personal information and security preferences.</p>
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
        <div className="lg:col-span-1 space-y-2">
          <button onClick={() => setTab("profile")} className={"w-full flex items-center gap-2 px-4 py-3 rounded-xl text-sm font-bold border " + (tab === "profile" ? "bg-white border-sky-200 text-sky-600 shadow-sm" : "border-transparent text-slate-500 hover:bg-white")}>
            <UserIcon className="w-4 h-4" /> Profile
          </button>
          <button onClick={() => setTab("security")} className={"w-full flex items-center gap-2 px-4 py-3 rounded-xl text-sm font-bold border " + (tab === "security" ? "bg-white border-sky-200 text-sky-600 shadow-sm" : "border-transparent text-slate-500 hover:bg-white")}>
            <Shield className="w-4 h-4" /> Security
          </button>
        </div>
        <div className="lg:col-span-3 space-y-6">
          {tab === "profile" && (<>
            <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
              <div className="h-24 bg-slate-900" />
              <div className="px-6 pb-6 -mt-10 flex items-end gap-4">
                <button onClick={() => fileRef.current?.click()} className="relative w-20 h-20 rounded-2xl border-4 border-white shadow-md overflow-hidden bg-gradient-to-br from-sky-500 to-indigo-600 group shrink-0">
                  {user.avatarUrl ? <img src={user.avatarUrl} alt="avatar" className="w-full h-full object-cover" /> : <span className="w-full h-full flex items-center justify-center text-2xl font-black text-white">{(user.name || "G")[0].toUpperCase()}</span>}
                  <span className="absolute inset-0 bg-black/50 opacity-0 group-hover:opacity-100 transition-opacity flex flex-col items-center justify-center text-white text-[10px] font-bold">
                    {uploading ? <Loader2 className="w-4 h-4 animate-spin" /> : <><Camera className="w-4 h-4 mb-0.5" /> UPLOAD</>}
                  </span>
                </button>
                <input ref={fileRef} type="file" accept="image/*" className="hidden" onChange={onAvatar} />
                <div className="pb-1">
                  <h2 className="text-lg font-extrabold text-slate-900">{user.name}</h2>
                  <p className="text-xs text-slate-500">{user.email}</p>
                </div>
              </div>
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 space-y-5">
              <h3 className="text-sm font-bold text-slate-800">Personal Information</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div><label className={lbl}>First Name</label><input value={first} onChange={(e) => setFirst(e.target.value)} className={inp} /></div>
                <div><label className={lbl}>Last Name</label><input value={last} onChange={(e) => setLast(e.target.value)} className={inp} /></div>
                <div><label className={lbl}>Email Address (cannot be changed)</label><input value={user.email} disabled className={inp + " bg-slate-100 text-slate-500 cursor-not-allowed"} /></div>
                <div><label className={lbl}>Phone Number</label><input value={phone} onChange={(e) => setPhone(e.target.value)} className={inp} /></div>
                <div className="sm:col-span-2"><label className={lbl}>Company Name</label><input value={company} onChange={(e) => setCompany(e.target.value)} className={inp} /></div>
              </div>
              <div className="flex justify-end">
                <button onClick={onSave} disabled={saving} className="px-6 py-2.5 bg-sky-600 hover:bg-sky-700 text-white text-sm font-bold rounded-xl flex items-center gap-2 disabled:bg-slate-300">
                  {saving ? <><Loader2 className="w-4 h-4 animate-spin" /> Saving...</> : <><Save className="w-4 h-4" /> Save Changes</>}
                </button>
              </div>
            </div>
          </>)}
          {tab === "security" && (
            <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 space-y-5">
              <h3 className="text-sm font-bold text-slate-800 flex items-center gap-2"><Lock className="w-4 h-4" /> Change Password</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div><label className={lbl}>New Password</label><input type="password" value={pw} onChange={(e) => setPw(e.target.value)} className={inp} /></div>
                <div><label className={lbl}>Confirm Password</label><input type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} className={inp} /></div>
              </div>
              <div className="flex justify-end">
                <button onClick={onPassword} disabled={pwBusy} className="px-6 py-2.5 bg-slate-900 hover:bg-slate-800 text-white text-sm font-bold rounded-xl flex items-center gap-2 disabled:bg-slate-300">
                  {pwBusy ? <><Loader2 className="w-4 h-4 animate-spin" /> Updating...</> : "Update Password"}
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
      {toast && (
        <div className={"fixed bottom-6 right-6 px-5 py-4 rounded-xl shadow-lg border text-sm font-bold flex items-center gap-2 " + (toast.type === "success" ? "bg-emerald-50 border-emerald-200 text-emerald-800" : "bg-rose-50 border-rose-200 text-rose-800")}>
          {toast.type === "success" ? <CheckCircle2 className="w-4 h-4" /> : <AlertCircle className="w-4 h-4" />} {toast.message}
        </div>
      )}
    </div>
  );
}
