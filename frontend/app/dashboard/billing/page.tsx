"use client";
import React, { useState, useEffect } from "react";
import { CreditCard, X, CheckCircle2, AlertTriangle, Loader2, UploadCloud, Copy, Wallet, Landmark, Check, Globe, Banknote } from "lucide-react";
import { createBrowserClient } from "@supabase/ssr";
import { useUser } from "@/context/UserContext";

const PLANS = [
  { id: "free", name: "Starter", priceUSD: 0, pricePKR: 0, oldPKR: 0, off: 0, scans: 50, billing: "lifetime", features: ["50 scans (lifetime)", "Invoice + PL + B/L cross-match", "QR-verified PDF report", "Rs 2 / extra scan"] },
  { id: "basic", name: "Basic", priceUSD: 1.07, pricePKR: 300, oldPKR: 550, off: 45, scans: 150, billing: "monthly", features: ["150 scans/mo - Rs 2/scan", "All 56 compliance checks", "Rule on/off controls", "Rs 2 / extra scan"] },
  { id: "pro", name: "Pro", priceUSD: 2.86, pricePKR: 800, oldPKR: 1400, off: 43, scans: 400, billing: "monthly", features: ["400 scans/mo - Rs 2/scan", "All 56 compliance checks", "History & dashboard", "Rs 2 / extra scan"] },
  { id: "business", name: "Business", priceUSD: 7.14, pricePKR: 2000, oldPKR: 3350, off: 40, scans: 1000, billing: "monthly", features: ["1,000 scans/mo - Rs 2/scan", "All 56 compliance checks", "In-app support", "Rs 2 / extra scan"] },
  { id: "annual_pro", name: "Pro Annual", priceUSD: 34.29, pricePKR: 9600, oldPKR: 14000, off: 31, scans: 4800, billing: "yearly", features: ["4,800 scans/yr - Rs 2/scan", "One payment, full year", "All 56 compliance checks", "Rs 2 / extra scan"] },
];
const suffixOf = (b: string) => (b === "yearly" ? "/yr" : b === "lifetime" ? "" : "/mo");

export default function BillingPage() {
  const { user, updateUser } = useUser();
  const [isPricingModalOpen, setIsPricingModalOpen] = useState(false);
  const [isPaymentModalOpen, setIsPaymentModalOpen] = useState(false);
  const [selectedPlanForPayment, setSelectedPlanForPayment] = useState<any>(null);
  const [paymentMethod, setPaymentMethod] = useState<string>("");
  const [transactionId, setTransactionId] = useState("");
  const [screenshotBase64, setScreenshotBase64] = useState<string>("");
  const [agreeTerms, setAgreeTerms] = useState(false);
  const [isSubmittingProof, setIsSubmittingProof] = useState(false);
  const [hasPendingPayment, setHasPendingPayment] = useState(false);
  const [pendingPlanName, setPendingPlanName] = useState("");
  const [scansUsed, setScansUsed] = useState(0);
  const [scansLimit, setScansLimit] = useState(50);
  const [cycleEndDate, setCycleEndDate] = useState<string>("Lifetime");
  const [isExpired, setIsExpired] = useState(false);
  const [toast, setToast] = useState<any>(null);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const supabase = createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
        const { data: { session } } = await supabase.auth.getSession();
        if (!session?.access_token) return;
        const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
        const res = await fetch(`${backendUrl}/api/usage/me`, { headers: { Authorization: `Bearer ${session.access_token}` } });
        if (!res.ok) return;
        const u = await res.json();
        if (!alive) return;
        setScansUsed(u.scans_used ?? 0);
        setScansLimit(u.scans_limit ?? 50);
        setCycleEndDate(u.subscription_end_date ? new Date(u.subscription_end_date).toLocaleDateString() : ((u.plan || "free") === "free" ? "Lifetime" : "N/A"));
        setIsExpired(!!u.expired);
      } catch {}
    })();
    (async () => {
      try {
        const sb2 = createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
        const { data: { session: s2 } } = await sb2.auth.getSession();
        if (s2?.access_token) {
          const mr = await fetch((process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000") + "/api/engagement/payment/mine", { headers: { Authorization: `Bearer ${s2.access_token}` } });
          if (mr.ok) { const pr = ((await mr.json()).payments || []).find((x: any) => (x.status || "").toLowerCase() === "pending"); if (pr) { setHasPendingPayment(true); setPendingPlanName(pr.plan_name || pr.plan_id); } }
        }
      } catch {}
    })();
    return () => { alive = false; };
  }, [user.name]);

  useEffect(() => { if (toast) { const t = setTimeout(() => setToast(null), 3000); return () => clearTimeout(t); } }, [toast]);

  const currentPlanId = user.plan || "free";
  const currentPlan = PLANS.find(p => p.id === currentPlanId) || PLANS[0];
  const isLimitReached = scansUsed >= scansLimit || isExpired;

  const handleSelectPlanClick = (plan: any) => {
    if (plan.id === currentPlanId) return;
    if (plan.priceUSD === 0) {
      updateUser({ plan: plan.id });
      setToast({ message: `Switched to ${plan.name}`, type: "success" });
      setIsPricingModalOpen(false);
    } else {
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
    if (!agreeTerms) { setToast({ message: "Please accept the Terms of Service and Privacy Policy.", type: "error" }); return; }
    setIsSubmittingProof(true);
    const supabase = createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
    const { data: { session } } = await supabase.auth.getSession();
    if (!session?.access_token) { setToast({ message: "Login required to submit payment.", type: "error" }); setIsSubmittingProof(false); return; }
    const pr = await fetch((process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000") + "/api/engagement/payment/request", {
      method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${session.access_token}` },
      body: JSON.stringify({ plan_id: selectedPlanForPayment.id, plan_name: selectedPlanForPayment.name, amount_usd: selectedPlanForPayment.priceUSD, method: paymentMethod, transaction_id: transactionId, screenshot: screenshotBase64 }),
    });
    if (!pr.ok) { setToast({ message: "Could not submit payment.", type: "error" }); setIsSubmittingProof(false); return; }
    setIsSubmittingProof(false); setIsPaymentModalOpen(false); setHasPendingPayment(true);
    setPendingPlanName(selectedPlanForPayment.name);
    setToast({ message: "Payment submitted! Admin will review it shortly.", type: "success" });
  };
  const copyToClipboard = (text: string) => { navigator.clipboard.writeText(text); setToast({ message: "Copied!", type: "success" }); };

  const METHODS = [
    { id: "Meezan", label: "Meezan", icon: Landmark, on: "border-purple-600 bg-purple-50 text-purple-700" },
    { id: "JazzCash", label: "JazzCash", icon: Wallet, on: "border-rose-600 bg-rose-50 text-rose-700" },
    { id: "Payoneer", label: "Payoneer (Intl)", icon: Globe, on: "border-sky-600 bg-sky-50 text-sky-700" },
  ];

  return (
    <div className="p-4 sm:p-8 max-w-7xl mx-auto space-y-6 sm:space-y-8 animate-in fade-in">
      <div>
        <h1 className="text-2xl font-extrabold text-slate-900">Billing & Subscription</h1>
        <p className="text-sm text-slate-500 mt-1">Manage your plan, track usage, and view payment history.</p>
      </div>
      {hasPendingPayment && (
        <div className="bg-amber-50 border border-amber-200 rounded-xl p-5 flex items-start gap-3 animate-in fade-in shadow-sm">
          <AlertTriangle className="w-6 h-6 text-amber-600 shrink-0" />
          <div>
            <h4 className="text-sm font-bold text-amber-800">Upgrade Pending Approval</h4>
            <p className="text-xs text-amber-700 mt-1">You requested to upgrade to <strong>{pendingPlanName}</strong>. Our admin is reviewing your payment.</p>
          </div>
        </div>
      )}
      <div className={`rounded-2xl p-6 sm:p-8 text-white flex flex-col sm:flex-row sm:items-center justify-between gap-6 shadow-md ${isExpired || isLimitReached ? "bg-rose-600" : "bg-slate-900"}`}>
        <div>
          <div className="flex items-center gap-2 mb-2">{isExpired ? <span className="px-2.5 py-1 bg-black/30 text-rose-200 text-[10px] font-bold uppercase rounded-lg">Expired</span> : <span className="px-2.5 py-1 bg-white/20 text-white text-[10px] font-bold uppercase rounded-lg">Active</span>}</div>
          <h4 className="text-3xl font-extrabold capitalize">{currentPlan.name} Plan</h4>
          <p className="text-sm text-white/80 mt-2">{currentPlan.features.join(" · ")}</p>
        </div>
        <div className="flex flex-col items-start sm:items-end gap-3">
          <p className="text-3xl font-bold">${currentPlan.priceUSD} <span className="text-xs text-white/60 font-normal ml-2">Rs {currentPlan.pricePKR}{suffixOf(currentPlan.billing)}</span></p>
          <button onClick={() => setIsPricingModalOpen(true)} className="px-6 py-2.5 bg-white text-slate-900 font-bold text-sm rounded-xl">Renew / Upgrade</button>
        </div>
      </div>
      <div className="bg-white rounded-2xl border p-6">
        <div className="flex justify-between items-center mb-6"> <h3 className="text-lg font-bold text-slate-900">Usage & Limits</h3> <p className={`text-xs font-semibold px-3 py-1 rounded-lg ${isExpired ? "bg-rose-50 text-rose-600" : "bg-slate-100"}`}>{isExpired ? "Expired" : `Ends ${cycleEndDate}`}</p> </div>
        <div className="flex justify-between items-end mb-2"> <p className="text-sm font-bold text-slate-800">Document Scans</p> <p className="text-sm text-slate-700"> <span className={`font-bold ${isExpired || isLimitReached ? "text-rose-600" : "text-sky-600"}`}>{scansUsed}</span> / {scansLimit} </p> </div>
        <div className="w-full bg-slate-100 rounded-full h-3"> <div className={`h-3 rounded-full ${isExpired || isLimitReached ? "bg-rose-500" : "bg-sky-500"}`} style={{ width: `${Math.min((scansUsed / Math.max(scansLimit, 1)) * 100, 100)}%` }}></div> </div>
      </div>
      {isPricingModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm">
          <div className="bg-slate-50 rounded-3xl shadow-2xl w-full max-w-6xl max-h-[90vh] overflow-y-auto">
            <div className="p-6 border-b flex justify-between items-center bg-white sticky top-0 z-10">
              <div><h2 className="text-2xl font-extrabold">Choose Your Plan</h2><p className="text-sm text-slate-500">Launch offer: Rs 2 per scan (up to 45% off). Extra scan Rs 2. Prices in USD & PKR.</p></div>
              <button onClick={() => setIsPricingModalOpen(false)} className="p-2 hover:bg-slate-200 rounded-full"><X className="w-6 h-6 text-slate-500" /></button>
            </div>
            <div className="p-4 sm:p-8 grid grid-cols-1 md:grid-cols-3 lg:grid-cols-5 gap-4">
              {PLANS.map(plan => {
                const isCurrent = plan.id === currentPlanId && !isExpired;
                return (
                  <div key={plan.id} className={`bg-white rounded-2xl border-2 p-5 flex flex-col relative ${isCurrent ? "border-sky-500 shadow-md" : "border-slate-200"}`}>
                    {isCurrent && (<span className="absolute -top-3 left-1/2 -translate-x-1/2 bg-sky-500 text-white text-[10px] font-bold px-3 py-1 rounded-full flex items-center gap-1"><Check className="w-3 h-3" /> Current</span>)}
                    <h3 className="text-lg font-bold text-slate-900 mt-2">{plan.name}</h3>
                    <div className="my-4">
                      {plan.off > 0 && <span className="inline-block mb-1 px-2 py-0.5 rounded-md bg-emerald-100 text-emerald-700 text-[10px] font-extrabold">{plan.off}% OFF</span>}
                      <div><span className="text-2xl font-extrabold">${plan.priceUSD}</span><span className="text-sm text-slate-500">{suffixOf(plan.billing)}</span></div>
                      <p className="text-xs font-bold text-slate-500 mt-1">Rs {plan.pricePKR}{suffixOf(plan.billing)}{plan.oldPKR > 0 && <span className="ml-2 line-through text-slate-400 font-normal">Rs {plan.oldPKR}</span>}</p>
                    </div>
                    <ul className="flex-1 space-y-3 mb-6 text-sm">{plan.features.map((f, i) => <li key={i} className="flex items-start gap-2 text-slate-600"><CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" /><span>{f}</span></li>)}</ul>
                    <button onClick={() => handleSelectPlanClick(plan)} disabled={isCurrent} className={`w-full py-2.5 rounded-xl font-bold text-sm flex items-center justify-center gap-2 transition-all ${isCurrent ? "bg-emerald-50 text-emerald-600 border border-emerald-200 cursor-default" : "bg-slate-900 text-white hover:bg-slate-800"}`}>
                      {isCurrent ? <><Check className="w-4 h-4" /> Active</> : "Select Plan"}
                    </button>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}
      {isPaymentModalOpen && selectedPlanForPayment && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm">
          <div className="bg-white rounded-2xl w-full max-w-md max-h-[95vh] overflow-y-auto">
            <div className="flex justify-between items-center p-5 border-b bg-slate-50 sticky top-0 z-10">
              <div className="flex items-center gap-3">
                <button onClick={() => setIsPaymentModalOpen(false)} className="p-1.5 hover:bg-slate-200 rounded-lg"><X className="w-5 h-5 text-slate-500" /></button>
                <h3 className="text-lg font-bold">Checkout</h3>
              </div>
              <div className="text-sm font-bold text-sky-600 bg-sky-50 px-3 py-1 rounded-full">${selectedPlanForPayment.priceUSD} · Rs {selectedPlanForPayment.pricePKR}</div>
            </div>
            <div className="p-5 space-y-6">
              <div>
                <h4 className="text-sm font-bold mb-3">1. Choose Payment Method</h4>
                <div className="grid grid-cols-2 gap-3">
                  {METHODS.map(m => (
                    <button key={m.id} onClick={() => setPaymentMethod(m.id)} className={`py-3 rounded-xl border-2 font-bold text-sm flex flex-col items-center gap-1.5 ${paymentMethod === m.id ? m.on : "border-slate-200"}`}>
                      <m.icon className="w-5 h-5" /> {m.label}
                    </button>
                  ))}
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
                    ) : paymentMethod === "JazzCash" ? (
                      <div className="space-y-3">
                        <div className="bg-white/5 p-2 rounded-lg"><p className="text-[10px] text-slate-400">Title</p><p className="text-sm font-bold">MUHAMMAD UMAIR</p></div>
                        <div className="bg-white/5 p-2 rounded-lg flex justify-between"><div><p className="text-[10px] text-slate-400">JazzCash Number</p><p className="text-sm font-mono font-bold">03716912498</p></div><button onClick={() => copyToClipboard("03716912498")} className="text-sky-400"><Copy className="w-4 h-4" /></button></div>
                      </div>
                    ) : (
                      <div className="space-y-3">
                        <div className="bg-white/5 p-2 rounded-lg"><p className="text-[10px] text-slate-400">Method</p><p className="text-sm font-bold">{paymentMethod === "Payoneer" ? "Payoneer (card, any country)" : paymentMethod === "SWIFT" ? "Bank Wire / Wise (Meezan, SWIFT MEZNPKKA)" : "Western Union / MoneyGram"}</p></div>
                        <div className="bg-white/5 p-2 rounded-lg"><p className="text-[10px] text-slate-400">How to pay</p><p className="text-xs leading-5 text-slate-200">{paymentMethod === "Payoneer" ? "We email you a Payoneer payment request; pay by card from any country (incl. India). Then enter the reference ID + screenshot below." : paymentMethod === "SWIFT" ? "We share our Meezan IBAN + SWIFT (MEZNPKKA); pay via Wise or SWIFT wire from any country. Then enter the reference ID + screenshot below." : "Send to MUHAMMAD UMAIR (Pakistan); receiver city shared after submit. Enter the control number + screenshot below."}</p></div>
                      </div>
                    )}
                    <div className="flex justify-between items-center mt-4 pt-4 border-t border-slate-700"><p className="text-sm font-semibold text-slate-300">Total</p><p className="text-xl font-bold text-amber-400">PKR {selectedPlanForPayment.pricePKR}</p></div>
                  </div>
                  <div>
                    <h4 className="text-sm font-bold mb-3">2. Verify Payment</h4>
                    <form onSubmit={handleSubmitPayment} className="space-y-4">
                      <div><label className="block text-xs font-bold text-slate-600 mb-1">Transaction / Reference ID</label><input type="text" value={transactionId} onChange={(e) => setTransactionId(e.target.value)} required className="w-full px-4 py-2.5 border-2 rounded-xl" /></div>
                      <div><label className="block text-xs font-bold text-slate-600 mb-1">Attach Screenshot</label><div className="border-2 border-dashed rounded-xl p-4 text-center relative cursor-pointer"><input type="file" onChange={handleFileUpload} className="absolute inset-0 w-full h-full opacity-0 cursor-pointer" required={!screenshotBase64} />{screenshotBase64 ? <div className="text-emerald-600 font-bold text-sm"><CheckCircle2 className="w-5 h-5 mx-auto mb-1" /> Attached</div> : <div className="text-slate-500"><UploadCloud className="w-6 h-6 mx-auto mb-1" /><span className="text-sm font-semibold">Upload</span></div>}</div></div>
                      <label className="flex items-start gap-2 text-xs text-slate-600"><input type="checkbox" required checked={agreeTerms} onChange={e => setAgreeTerms(e.target.checked)} className="mt-0.5 w-4 h-4 accent-sky-600" /><span>I have read and agree to the <a href="/terms" target="_blank" className="text-sky-600 font-semibold underline">Terms of Service</a>, <a href="/privacy" target="_blank" className="text-sky-600 font-semibold underline">Privacy Policy</a> and <a href="/disclaimer" target="_blank" className="text-sky-600 font-semibold underline">Disclaimer</a>. I confirm the payment details are genuine.</span></label>
                      <button type="submit" disabled={isSubmittingProof || !transactionId || !screenshotBase64 || !agreeTerms} className="w-full py-3 bg-sky-600 text-white font-bold rounded-xl disabled:bg-slate-300">{isSubmittingProof ? <><Loader2 className="w-5 h-5 animate-spin" /> Submitting...</> : "Submit for Approval"}</button>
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