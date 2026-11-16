"use client";

import React, { useState, useEffect, useRef } from "react";
import Image from "next/image";
import { User, Mail, Shield, Key, Save, Camera, CheckCircle2, AlertCircle, Building2, Phone, Loader2 } from "lucide-react";
import { useUser } from "@/context/UserContext";

interface PasswordData { current: string; newPass: string; confirm: string; }
interface ToastState { message: string; type: "success" | "error"; }

export default function ProfilePage() {
  const { user, updateUser } = useUser();
  
  const [profile, setProfile] = useState({
    firstName: user.name.split(" ")[0] || "Guest",
    lastName: user.name.split(" ")[1] || "User",
    email: user.email,
    company: "Orbit AI Enterprises",
    phone: "+92 300 1234567",
  });

  const [passwords, setPasswords] = useState<PasswordData>({ current: "", newPass: "", confirm: "" });
  const [is2FAEnabled, setIs2FAEnabled] = useState(false);
  const [toast, setToast] = useState<ToastState | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [isChangingPass, setIsChangingPass] = useState(false);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const previousObjectUrlRef = useRef<string | null>(null);

  useEffect(() => {
    if (toast) { const timer = setTimeout(() => setToast(null), 3000); return () => clearTimeout(timer); }
  }, [toast]);

  useEffect(() => {
    return () => { if (previousObjectUrlRef.current) URL.revokeObjectURL(previousObjectUrlRef.current); };
  }, []);

  const handleProfileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const { name, value } = e.target;
    setProfile((prev) => ({ ...prev, [name]: value }));
  };

  const handlePasswordChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const { name, value } = e.target;
    setPasswords((prev) => ({ ...prev, [name]: value }));
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!profile.firstName.trim() || !profile.lastName.trim() || !profile.phone.trim() || !profile.company.trim()) {
      setToast({ message: "All fields are required.", type: "error" });
      return;
    }
    setIsSaving(true);
    await new Promise((r) => setTimeout(r, 1000));
    updateUser({ name: `${profile.firstName} ${profile.lastName}` });
    setIsSaving(false);
    setToast({ message: "Profile updated successfully!", type: "success" });
  };

  const handleUpdatePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (passwords.newPass.length < 8) { setToast({ message: "Password must be at least 8 characters long.", type: "error" }); return; }
    if (!/[A-Z]/.test(passwords.newPass)) { setToast({ message: "Password must contain at least one uppercase letter.", type: "error" }); return; }
    if (!/[a-z]/.test(passwords.newPass)) { setToast({ message: "Password must contain at least one lowercase letter.", type: "error" }); return; }
    if (!/[0-9]/.test(passwords.newPass)) { setToast({ message: "Password must contain at least one number.", type: "error" }); return; }
    if (passwords.newPass !== passwords.confirm) { setToast({ message: "New passwords do not match!", type: "error" }); return; }
    
    setIsChangingPass(true);
    await new Promise((r) => setTimeout(r, 1500));
    setIsChangingPass(false);
    setToast({ message: "Password updated successfully!", type: "success" });
    setPasswords({ current: "", newPass: "", confirm: "" });
  };

  const handleAvatarClick = () => { fileInputRef.current?.click(); };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (!file.type.startsWith("image/")) { setToast({ message: "Please select a valid image file.", type: "error" }); return; }
    
    if (previousObjectUrlRef.current) URL.revokeObjectURL(previousObjectUrlRef.current);
    const objectUrl = URL.createObjectURL(file);
    previousObjectUrlRef.current = objectUrl;
    
    // This updates the image globally (Sidebar, TopBar, etc.)
    updateUser({ avatarUrl: objectUrl });
    setToast({ message: "Avatar updated successfully.", type: "success" });
  };

  return (
    <div className="p-4 sm:p-8 max-w-7xl mx-auto space-y-6 sm:space-y-8 animate-in fade-in duration-500">
      <div>
        <h1 className="text-xl sm:text-2xl font-extrabold text-slate-900 tracking-tight">Account Settings</h1>
        <p className="text-xs sm:text-sm text-slate-500 mt-1">Manage your personal information and security preferences.</p>
      </div>

      <div className="flex flex-col lg:grid lg:grid-cols-4 gap-4 sm:gap-8">
        
        {/* Mobile Tabs / Desktop Sidebar */}
        <div className="flex lg:flex-col overflow-x-auto lg:space-y-2 gap-2 pb-2 lg:pb-0 border-b lg:border-b-0 border-slate-200">
          <button className="flex-shrink-0 flex items-center gap-2 px-3 py-2 sm:px-4 sm:py-3 bg-white border border-slate-200 text-sky-600 font-bold text-xs sm:text-sm rounded-xl shadow-sm text-left">
            <User className="w-3.5 h-3.5 sm:w-4 sm:h-4" /> Profile
          </button>
          <button className="flex-shrink-0 flex items-center gap-2 px-3 py-2 sm:px-4 sm:py-3 bg-transparent hover:bg-slate-100 text-slate-600 font-medium text-xs sm:text-sm rounded-xl text-left">
            <Shield className="w-3.5 h-3.5 sm:w-4 sm:h-4" /> Security
          </button>
          <button className="flex-shrink-0 flex items-center gap-2 px-3 py-2 sm:px-4 sm:py-3 bg-transparent hover:bg-slate-100 text-slate-600 font-medium text-xs sm:text-sm rounded-xl text-left">
            <Key className="w-3.5 h-3.5 sm:w-4 sm:h-4" /> API Keys
          </button>
        </div>

        <div className="lg:col-span-3 space-y-4 sm:space-y-6">
          
          {/* Profile Header Card */}
          <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
            <div className="h-24 sm:h-32 bg-gradient-to-r from-slate-900 to-slate-800"></div>
            <div className="px-4 sm:px-8 pb-6 sm:pb-8 flex flex-col sm:flex-row items-center sm:items-end gap-4 sm:gap-6 -mt-12 sm:-mt-16">
              
              {/* Avatar */}
              <div className="relative group cursor-pointer" onClick={handleAvatarClick}>
                <div className="w-20 h-20 sm:w-32 sm:h-32 rounded-2xl bg-white p-1 shadow-lg relative overflow-hidden">
                  <div className="w-full h-full rounded-xl bg-gradient-to-tr from-sky-500 to-indigo-500 flex items-center justify-center text-white text-3xl sm:text-4xl font-bold overflow-hidden">
                    {user.avatarUrl ? (
                      <Image src={user.avatarUrl} alt="Avatar" width={128} height={128} className="w-full h-full object-cover" unoptimized />
                    ) : (profile.firstName.charAt(0).toUpperCase())}
                  </div>
                </div>
                <div className="absolute inset-1 bg-black/50 rounded-xl opacity-0 group-hover:opacity-100 flex flex-col items-center justify-center transition-opacity">
                  <Camera className="w-5 h-5 sm:w-6 sm:h-6 text-white mb-1" />
                  <span className="text-[9px] sm:text-[10px] font-bold text-white uppercase tracking-wider">Upload</span>
                </div>
                <input type="file" ref={fileInputRef} onChange={handleFileChange} accept="image/*" className="hidden" />
              </div>

              <div className="flex-1 text-center sm:text-left mb-1 sm:mb-2">
                <h2 className="text-xl sm:text-2xl font-bold text-slate-900">{profile.firstName} {profile.lastName}</h2>
                <p className="text-xs sm:text-sm text-slate-500 flex items-center justify-center sm:justify-start gap-1.5 mt-1">
                  <Mail className="w-3.5 h-3.5 sm:w-4 sm:h-4" /> {profile.email}
                </p>
              </div>

              <div className="mb-1 sm:mb-2">
                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-slate-100 text-slate-700 text-[10px] sm:text-xs font-bold uppercase tracking-wider border border-slate-200">
                  <Shield className="w-3 h-3 sm:w-3.5 sm:h-3.5" /> Admin
                </span>
              </div>
            </div>
          </div>

          {/* Personal Information Form */}
          <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4 sm:p-8">
            <div className="mb-4 sm:mb-6">
              <h3 className="text-base sm:text-lg font-bold text-slate-900">Personal Information</h3>
              <p className="text-xs sm:text-sm text-slate-500">Update your personal details here.</p>
            </div>
            <form onSubmit={handleSaveProfile} className="space-y-4 sm:space-y-5" noValidate>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 sm:gap-5">
                <div>
                  <label className="block text-xs sm:text-sm font-semibold text-slate-700 mb-1">First Name</label>
                  <input type="text" name="firstName" value={profile.firstName} onChange={handleProfileChange} className="w-full px-3 py-2 sm:px-4 sm:py-2.5 border border-slate-300 rounded-xl text-xs sm:text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 transition-all" />
                </div>
                <div>
                  <label className="block text-xs sm:text-sm font-semibold text-slate-700 mb-1">Last Name</label>
                  <input type="text" name="lastName" value={profile.lastName} onChange={handleProfileChange} className="w-full px-3 py-2 sm:px-4 sm:py-2.5 border border-slate-300 rounded-xl text-xs sm:text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 transition-all" />
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 sm:gap-5">
                <div>
                  <label className="block text-xs sm:text-sm font-semibold text-slate-700 mb-1">Email Address</label>
                  <div className="relative">
                    <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none"><Mail className="w-3.5 h-3.5 sm:w-4 sm:h-4 text-slate-400" /></div>
                    <input type="email" name="email" value={profile.email} onChange={handleProfileChange} className="w-full pl-8 sm:pl-10 pr-3 sm:pr-4 py-2 sm:py-2.5 border border-slate-300 rounded-xl text-xs sm:text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 transition-all bg-slate-50 text-slate-500 cursor-not-allowed" disabled />
                  </div>
                </div>
                <div>
                  <label className="block text-xs sm:text-sm font-semibold text-slate-700 mb-1">Phone Number</label>
                  <div className="relative">
                    <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none"><Phone className="w-3.5 h-3.5 sm:w-4 sm:h-4 text-slate-400" /></div>
                    <input type="tel" name="phone" value={profile.phone} onChange={handleProfileChange} className="w-full pl-8 sm:pl-10 pr-3 sm:pr-4 py-2 sm:py-2.5 border border-slate-300 rounded-xl text-xs sm:text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 transition-all" />
                  </div>
                </div>
              </div>
              <div>
                <label className="block text-xs sm:text-sm font-semibold text-slate-700 mb-1">Company Name</label>
                <div className="relative">
                  <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none"><Building2 className="w-3.5 h-3.5 sm:w-4 sm:h-4 text-slate-400" /></div>
                  <input type="text" name="company" value={profile.company} onChange={handleProfileChange} className="w-full pl-8 sm:pl-10 pr-3 sm:pr-4 py-2 sm:py-2.5 border border-slate-300 rounded-xl text-xs sm:text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 transition-all" />
                </div>
              </div>
              <div className="flex justify-end pt-3 sm:pt-4 border-t border-slate-100">
                <button type="submit" disabled={isSaving} className="w-full sm:w-auto flex items-center justify-center gap-2 px-4 py-2 sm:px-6 sm:py-2.5 bg-sky-600 hover:bg-sky-700 disabled:bg-sky-400 text-white font-bold text-xs sm:text-sm rounded-xl transition-colors shadow-sm">
                  {isSaving ? (<><Loader2 className="w-3.5 h-3.5 sm:w-4 sm:h-4 animate-spin" /> Saving...</>) : (<><Save className="w-3.5 h-3.5 sm:w-4 sm:h-4" /> Save Changes</>)}
                </button>
              </div>
            </form>
          </div>

          {/* Security Settings Form */}
          <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4 sm:p-8">
            <div className="mb-4 sm:mb-6">
              <h3 className="text-base sm:text-lg font-bold text-slate-900">Security Settings</h3>
              <p className="text-xs sm:text-sm text-slate-500">Manage your password and authentication methods.</p>
            </div>
            <form onSubmit={handleUpdatePassword} className="space-y-4 sm:space-y-5" noValidate>
              <div>
                <label className="block text-xs sm:text-sm font-semibold text-slate-700 mb-1">Current Password</label>
                <input type="password" name="current" value={passwords.current} onChange={handlePasswordChange} placeholder="Enter current password" className="w-full px-3 py-2 sm:px-4 sm:py-2.5 border border-slate-300 rounded-xl text-xs sm:text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 transition-all" />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 sm:gap-5">
                <div>
                  <label className="block text-xs sm:text-sm font-semibold text-slate-700 mb-1">New Password</label>
                  <input type="password" name="newPass" value={passwords.newPass} onChange={handlePasswordChange} placeholder="Enter new password" className="w-full px-3 py-2 sm:px-4 sm:py-2.5 border border-slate-300 rounded-xl text-xs sm:text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 transition-all" />
                  <p className="text-[9px] sm:text-[11px] text-slate-500 mt-1">Min 8 chars, 1 uppercase, 1 lowercase, 1 number.</p>
                </div>
                <div>
                  <label className="block text-xs sm:text-sm font-semibold text-slate-700 mb-1">Confirm New Password</label>
                  <input type="password" name="confirm" value={passwords.confirm} onChange={handlePasswordChange} placeholder="Confirm new password" className="w-full px-3 py-2 sm:px-4 sm:py-2.5 border border-slate-300 rounded-xl text-xs sm:text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 transition-all" />
                </div>
              </div>
              <div className="flex justify-end pt-2">
                <button type="submit" disabled={isChangingPass} className="w-full sm:w-auto flex items-center justify-center gap-2 px-4 py-2 sm:px-6 sm:py-2.5 bg-slate-900 hover:bg-slate-800 disabled:bg-slate-500 text-white font-bold text-xs sm:text-sm rounded-xl transition-colors shadow-sm">
                  {isChangingPass ? (<><Loader2 className="w-3.5 h-3.5 sm:w-4 sm:h-4 animate-spin" /> Updating...</>) : (<><Key className="w-3.5 h-3.5 sm:w-4 sm:h-4" /> Update Password</>)}
                </button>
              </div>
            </form>

            {/* 2FA Toggle */}
            <div className="mt-6 sm:mt-8 pt-4 sm:pt-6 border-t border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-3 sm:gap-4">
              <div>
                <h4 className="text-xs sm:text-sm font-bold text-slate-800 flex items-center gap-1.5"><Shield className="w-3.5 h-3.5 sm:w-4 sm:h-4 text-emerald-500" /> Two-Factor Authentication</h4>
                <p className="text-[10px] sm:text-xs text-slate-500 mt-1 max-w-md">Add an extra layer of security by requiring a verification code.</p>
              </div>
              <button type="button" onClick={() => setIs2FAEnabled(!is2FAEnabled)} aria-pressed={is2FAEnabled}
                className={`relative inline-flex h-5 w-9 sm:h-6 sm:w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none focus:ring-2 focus:ring-sky-500 focus:ring-offset-2 ${is2FAEnabled ? "bg-sky-600" : "bg-slate-200"}`}>
                <span className="sr-only">Toggle 2FA</span>
                <span aria-hidden="true" className={`pointer-events-none inline-block h-4 w-4 sm:h-5 sm:w-5 transform rounded-full bg-white shadow ring-0 transition duration-200 ease-in-out ${is2FAEnabled ? "translate-x-4 sm:translate-x-5" : "translate-x-0"}`} />
              </button>
            </div>
          </div>

        </div>
      </div>

      {toast && (
        <div className={`fixed bottom-4 right-4 sm:bottom-6 sm:right-6 flex items-center gap-2 sm:gap-3 px-3 py-2 sm:px-5 sm:py-4 rounded-xl shadow-lg border animate-in slide-in-from-bottom-5 z-[60] ${toast.type === "success" ? "bg-emerald-50 border-emerald-200 text-emerald-800" : "bg-rose-50 border-rose-200 text-rose-800"}`}>
          {toast.type === "success" ? <CheckCircle2 className="w-4 h-4 sm:w-5 sm:h-5 text-emerald-600" /> : <AlertCircle className="w-4 h-4 sm:w-5 sm:h-5 text-rose-600" />}
          <p className="text-[10px] sm:text-sm font-bold">{toast.message}</p>
        </div>
      )}
    </div>
  );
}
