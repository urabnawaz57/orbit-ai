// File: frontend/app/billing/page.tsx
"use client";
import { CheckCircle2, CreditCard } from "lucide-react";

export default function BillingPage() {
  return (
    <div className="p-8 max-w-4xl mx-auto">
      <h1 className="text-2xl font-bold text-slate-900 mb-2">Billing & Subscription</h1>
      <p className="text-sm text-slate-500 mb-8">Manage your plan and payment methods.</p>

      <div className="grid md:grid-cols-2 gap-6">
        {/* Current Plan */}
        <div className="bg-white border border-slate-200 rounded-xl p-6 shadow-sm">
          <div className="flex justify-between items-start mb-4">
            <div>
              <h2 className="text-lg font-bold text-slate-900">Pro Plan</h2>
              <p className="text-sm text-slate-500">Billed monthly</p>
            </div>
            <span className="bg-sky-100 text-sky-700 px-3 py-1 rounded-full text-xs font-bold">Active</span>
          </div>
          <div className="text-4xl font-bold text-slate-900 mb-6">$29<span className="text-sm font-normal text-slate-500">/mo</span></div>
          <ul className="space-y-3 mb-8">
            <li className="flex items-center gap-2 text-sm text-slate-600"><CheckCircle2 className="w-4 h-4 text-emerald-500" /> 500 Scans per month</li>
            <li className="flex items-center gap-2 text-sm text-slate-600"><CheckCircle2 className="w-4 h-4 text-emerald-500" /> Up to 10 Team members</li>
            <li className="flex items-center gap-2 text-sm text-slate-600"><CheckCircle2 className="w-4 h-4 text-emerald-500" /> Full API Access</li>
          </ul>
          <button className="w-full py-3 bg-slate-900 text-white font-bold rounded-xl hover:bg-slate-800 transition">Upgrade to Enterprise</button>
        </div>

        {/* Payment Method */}
        <div className="bg-white border border-slate-200 rounded-xl p-6 shadow-sm flex flex-col justify-between">
          <div>
            <h2 className="text-lg font-bold text-slate-900 mb-4">Payment Method</h2>
            <div className="flex items-center gap-4 p-4 border border-slate-200 rounded-lg bg-slate-50 mb-4">
              <CreditCard className="w-8 h-8 text-slate-400" />
              <div>
                <div className="font-semibold text-slate-800">Visa ending in 4242</div>
                <div className="text-xs text-slate-500">Expires 12/2026</div>
              </div>
            </div>
          </div>
          <button className="w-full py-3 bg-white border border-slate-300 text-slate-700 font-bold rounded-xl hover:bg-slate-50 transition">Update Payment Method</button>
        </div>
      </div>
    </div>
  );
}
