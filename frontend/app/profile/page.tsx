"use client";
import React, { useState, useRef } from "react";
import Image from "next/image";
import { User, Mail, Shield, Key, Save, Camera, CheckCircle2 } from "lucide-react";
import { useUser } from "@/context/UserContext";

export default function ProfilePage() {
  const { user, updateUser } = useUser();
  const [profile, setProfile] = useState({ firstName: user.name.split(" ")[0] || "Guest", lastName: user.name.split(" ")[1] || "User", email: user.email });
  const fileInputRef = useRef<HTMLInputElement>(null);
  const handleSave = async (e: React.FormEvent) => { e.preventDefault(); updateUser({ name: `${profile.firstName} ${profile.lastName}` }); alert("Profile updated!"); };
  const handleFile = (e: React.ChangeEvent<HTMLInputElement>) => { const file = e.target.files?.[0]; if (file) { const url = URL.createObjectURL(file); updateUser({ avatarUrl: url }); } };
  return (
    <div className="p-6 sm:p-8 max-w-7xl mx-auto space-y-6">
      <h1 className="text-xl sm:text-2xl font-extrabold">Account Settings</h1>
      <div className="bg-white rounded-2xl border p-6 sm:p-8">
        <div className="flex items-center gap-6 mb-8">
          <div className="relative cursor-pointer" onClick={() => fileInputRef.current?.click()}>
            <div className="w-20 h-20 sm:w-24 sm:h-24 rounded-2xl bg-sky-500 flex items-center justify-center text-white text-3xl font-bold overflow-hidden">{user.avatarUrl ? <Image src={user.avatarUrl} alt="U" width={96} height={96} className="w-full h-full object-cover" unoptimized /> : profile.firstName.charAt(0)}</div>
            <input type="file" ref={fileInputRef} onChange={handleFile} className="hidden" />
          </div>
          <div><h2 className="text-xl font-bold">{user.name}</h2><p className="text-sm text-slate-500">{user.email}</p></div>
        </div>
        <form onSubmit={handleSave} className="space-y-4 max-w-lg">
          <div><label className="text-sm font-bold">First Name</label><input value={profile.firstName} onChange={e => setProfile({...profile, firstName: e.target.value})} className="w-full border p-2.5 rounded-xl mt-1" /></div>
          <div><label className="text-sm font-bold">Last Name</label><input value={profile.lastName} onChange={e => setProfile({...profile, lastName: e.target.value})} className="w-full border p-2.5 rounded-xl mt-1" /></div>
          <button type="submit" className="px-6 py-2.5 bg-sky-600 text-white font-bold rounded-xl flex items-center gap-2"><Save className="w-4 h-4" /> Save Changes</button>
        </form>
      </div>
    </div>
  );
}
