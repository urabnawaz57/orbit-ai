"use client";
import React, { useState, useEffect } from "react";
import { CreditCard, X, CheckCircle2, AlertTriangle, Loader2, UploadCloud, Copy, Wallet, Landmark, Check, Globe, Banknote } from "lucide-react";
import { createBrowserClient } from "@supabase/ssr";
import { useUser } from "@/context/UserContext";

const PLANS = [
  { id: "free_trial", name: "Free Trial", pricePKR: 0, scans: 15, billing: "lifetime", features: ["15 credits on verified signup", "Credits never expire", "QR-verified PDF reports"] },
  { id: "starter_pack", name: "Starter Pack", pricePKR: 3000, scans: 200, billing: "lifetime", features: ["PKR 15 / credit", "Credits never expire"] },
  { id: "growth_pack", name: "Growth Pack", pricePKR: 6500, scans: 500, billing: "lifetime", features: ["PKR 13 / credit", "Credits never expire"] },
  { id: "business_pro", name: "Business Pro", pricePKR: 12000, scans: 1000, billing: "lifetime", features: ["PKR 12 / credit", "Credits never expire"] },
  { id: "custom_enterprise", name: "Custom Enterprise", pricePKR: 11011, scans: 1001, billing: "lifetime", features: ["1,001–10,000 credits", "PKR 10.50 minimum / credit", "Credits never expire"] },
];
const suffixOf = (_b: string) => "";

export default function BillingPage() {
  const { user, updateUser } = useUser();
  const [isPricingModalOpen, setIsPricingModalOpen] = useState(false);
  const [isPaymentModalOpen, setIsPaymentModalOpen] = useState(false);
  const [selectedPlanForPayment, setSelectedPlanForPayment] = useState<any>(null);
  const [paymentMethod, setPaymentMethod] = useState<string>("");
  const [transactionId, setTransactionId] = useState("");
  const [screenshotFile, setScreenshotFile] = useState<File | null>(null);
  const [screenshotPreview, setScreenshotPreview] = useState("");
  const [agreeTerms, setAgreeTerms] = useState(false);
  const [isSubmittingProof, setIsSubmittingProof] = useState(false);
  const [hasPendingPayment, setHasPendingPayment] = useState(false);
  const [pendingPlanName, setPendingPlanName] = useState("");
  const [customCreditCount, setCustomCreditCount] = useState(1001);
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
  useEffect(() => {
    if (!screenshotFile) { setScreenshotPreview(""); return; }
    const url = URL.createObjectURL(screenshotFile);
    setScreenshotPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [screenshotFile]);

  const currentPlanId = user.plan || "free";
  const currentPlan = PLANS.find(p => p.id === currentPlanId) || PLANS[0];
  const isLimitReached = scansUsed >= scansLimit || isExpired;

  const handleSelectPlanClick = (plan: any) => {
    if (plan.id === currentPlanId) return;
    if (plan.id === "free_trial") {
      setToast({ message: "Free trial credits are granted after email verification.", type: "error" });
    } else {
      if (plan.id === "custom_enterprise") {
        const credits = customCreditCount;
        plan = {
          ...plan,
          scans: credits,
          pricePKR: credits * (credits <= 2000 ? 11 : 10.5),
        };
      }
      setSelectedPlanForPayment(plan); setPaymentMethod(""); setTransactionId(""); setScreenshotFile(null);
      setIsPaymentModalOpen(true);
    }
  };
  const acceptScreenshot = (file?: File) => {
    if (!file) return;
    if (!["image/png", "image/jpeg", "image/webp"].includes(file.type) || file.size > 10 * 1024 * 1024) {
      setScreenshotFile(null);
      setToast({ message: "Choose a PNG, JPEG or WebP screenshot under 10 MB.", type: "error" });
      return;
    }
    setScreenshotFile(file);
  };
  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    acceptScreenshot(e.target.files?.[0]);
    e.target.value = "";
  };
  const handleSubmitPayment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!transactionId || !screenshotFile || !paymentMethod) { setToast({ message: "Fill all fields", type: "error" }); return; }
    if (!agreeTerms) { setToast({ message: "Please accept the Terms of Service and Privacy Policy.", type: "error" }); return; }
    setIsSubmittingProof(true);
    try {
      const supabase = createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
      const { data: { session } } = await supabase.auth.getSession();
      if (!session?.access_token) throw new Error("Login required to submit payment.");
      const body = new FormData();
      body.set("plan_id", selectedPlanForPayment.id);
      body.set("plan_name", selectedPlanForPayment.name);
      body.set("amount_pkr", String(selectedPlanForPayment.pricePKR));
      body.set("credits_to_add", String(selectedPlanForPayment.scans));
      body.set("method", paymentMethod);
      body.set("transaction_id", transactionId);
      body.set("screenshot", screenshotFile, screenshotFile.name);
      const pr = await fetch((process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000") + "/api/engagement/payment/request", {
        method: "POST", headers: { Authorization: `Bearer ${session.access_token}` }, body,
      });
      if (!pr.ok) {
        const response = await pr.json().catch(() => ({}));
        throw new Error(response.detail || "Could not submit payment.");
      }
      setIsPaymentModalOpen(false); setHasPendingPayment(true);
      setPendingPlanName(selectedPlanForPayment.name);
      setToast({ message: "Payment submitted! Admin will review it shortly.", type: "success" });
    } catch (error) {
      setToast({ message: error instanceof Error ? error.message : "Could not submit payment.", type: "error" });
    } finally {
      setIsSubmittingProof(false);
    }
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
          <p className="text-3xl font-bold">PKR {currentPlan.pricePKR.toLocaleString()}</p>
          <button onClick={() => setIsPricingModalOpen(true)} className="px-6 py-2.5 bg-white text-slate-900 font-bold text-sm rounded-xl">Renew / Upgrade</button>
        </div>
      </div>
      <div className="bg-white rounded-2xl border p-6">
        <div className="flex justify-between items-center mb-6"> <h3 className="text-lg font-bold text-slate-900">Usage & Limits</h3> <p className="text-xs font-semibold px-3 py-1 rounded-lg bg-slate-100">Credits never expire</p> </div>
        <div className="flex justify-between items-end mb-2"> <p className="text-sm font-bold text-slate-800">Document Scans</p> <p className="text-sm text-slate-700"> <span className={`font-bold ${isExpired || isLimitReached ? "text-rose-600" : "text-sky-600"}`}>{scansUsed}</span> / {scansLimit} </p> </div>
        <div className="w-full bg-slate-100 rounded-full h-3"> <div className={`h-3 rounded-full ${isExpired || isLimitReached ? "bg-rose-500" : "bg-sky-500"}`} style={{ width: `${Math.min((scansUsed / Math.max(scansLimit, 1)) * 100, 100)}%` }}></div> </div>
      </div>
      {isPricingModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm">
          <div className="bg-slate-50 rounded-3xl shadow-2xl w-full max-w-6xl max-h-[90vh] overflow-y-auto">
            <div className="p-6 border-b flex justify-between items-center bg-white sticky top-0 z-10">
              <div><h2 className="text-2xl font-extrabold">Choose Your Plan</h2><p className="text-sm text-slate-500">Buy scan credits in PKR. Credits remain available until used.</p></div>
              <button onClick={() => setIsPricingModalOpen(false)} className="p-2 hover:bg-slate-200 rounded-full"><X className="w-6 h-6 text-slate-500" /></button>
            </div>
            <div className="p-4 sm:p-8 grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-4">
              {PLANS.map(plan => {
                const isCurrent = plan.id === currentPlanId && !isExpired;
                return (
                  <div key={plan.id} className={`bg-white rounded-2xl border-2 p-5 flex flex-col relative ${isCurrent ? "border-sky-500 shadow-md" : "border-slate-200"}`}>
                    {isCurrent && (<span className="absolute -top-3 left-1/2 -translate-x-1/2 bg-sky-500 text-white text-[10px] font-bold px-3 py-1 rounded-full flex items-center gap-1"><Check className="w-3 h-3" /> Current</span>)}
                    <h3 className="text-lg font-bold text-slate-900 mt-2">{plan.name}</h3>
                    <div className="my-4">
                      <div><span className="text-2xl font-extrabold">PKR {(plan.id === "custom_enterprise" ? customCreditCount * (customCreditCount <= 2000 ? 11 : 10.5) : plan.pricePKR).toLocaleString()}</span></div>
                      <p className="text-xs font-bold text-slate-500 mt-1">{(plan.id === "custom_enterprise" ? customCreditCount : plan.scans).toLocaleString()} credits · no expiry</p>
                    </div>
                    <ul className="flex-1 space-y-3 mb-6 text-sm">{plan.features.map((f, i) => <li key={i} className="flex items-start gap-2 text-slate-600"><CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" /><span>{f}</span></li>)}</ul>
                    {plan.id === "custom_enterprise" && (
                      <div className="mb-5 space-y-2">
                        <label htmlFor="custom-credits" className="block text-xs font-bold text-slate-700">Exact credit quantity</label>
                        <input id="custom-credits" type="number" min={1001} max={10000} step={1} value={customCreditCount}
                          onChange={event => setCustomCreditCount(Math.max(1001, Math.min(10000, Number(event.target.value) || 1001)))}
                          className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-bold text-slate-900" />
                        <input type="range" min={1001} max={10000} step={1} value={customCreditCount}
                          onChange={event => setCustomCreditCount(Number(event.target.value))} aria-label="Custom credits"
                          className="w-full accent-sky-600" />
                        <p className="text-xs font-semibold text-slate-600">PKR {(customCreditCount * (customCreditCount <= 2000 ? 11 : 10.5)).toLocaleString()} total · PKR {customCreditCount <= 2000 ? "11.00" : "10.50"} / credit</p>
                      </div>
                    )}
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
              <div className="text-sm font-bold text-sky-600 bg-sky-50 px-3 py-1 rounded-full">PKR {selectedPlanForPayment.pricePKR.toLocaleString()}</div>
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
                    <div className="flex justify-between items-center mt-4 pt-4 border-t border-slate-700"><p className="text-sm font-semibold text-slate-300">Total</p><p className="text-xl font-bold text-amber-400">PKR {selectedPlanForPayment.pricePKR.toLocaleString()}</p></div>
                  </div>
                  <div>
                    <h4 className="text-sm font-bold mb-3">2. Verify Payment</h4>
                    <form onSubmit={handleSubmitPayment} className="space-y-4">
                      <div><label className="block text-xs font-bold text-slate-600 mb-1">Transaction / Reference ID</label><input type="text" value={transactionId} onChange={(e) => setTransactionId(e.target.value)} required className="w-full px-4 py-2.5 border-2 rounded-xl" /></div>
                      <div>
                        <label className="block text-xs font-bold text-slate-600 mb-1">Payment receipt</label>
                        <div onDragOver={event => event.preventDefault()} onDrop={event => { event.preventDefault(); acceptScreenshot(event.dataTransfer.files[0]); }}
                          className="relative cursor-pointer rounded-xl border-2 border-dashed border-slate-300 bg-slate-50 p-4 text-center transition-colors hover:border-sky-500">
                          <input type="file" accept="image/png,image/jpeg,image/webp" onChange={handleFileUpload} className="absolute inset-0 h-full w-full cursor-pointer opacity-0" required={!screenshotFile} aria-label="Upload payment receipt" />
                          {screenshotFile ? <div className="space-y-2 text-sm font-bold text-emerald-800">
                            {screenshotPreview && <img src={screenshotPreview} alt="Payment receipt preview" className="mx-auto max-h-40 max-w-full rounded-lg object-contain" />}
                            <span className="flex items-center justify-center gap-2"><CheckCircle2 className="h-4 w-4" />{screenshotFile.name}</span>
                          </div> : <div className="text-slate-600"><UploadCloud className="mx-auto mb-1 h-6 w-6 text-sky-700" /><span className="text-sm font-semibold">Drag a receipt here or browse</span><p className="mt-1 text-xs">PNG, JPEG or WebP · up to 10 MB</p></div>}
                        </div>
                      </div>
                      <label className="flex items-start gap-2 text-xs text-slate-600"><input type="checkbox" required checked={agreeTerms} onChange={e => setAgreeTerms(e.target.checked)} className="mt-0.5 w-4 h-4 accent-sky-600" /><span>I have read and agree to the <a href="/terms" target="_blank" className="text-sky-600 font-semibold underline">Terms of Service</a>, <a href="/privacy" target="_blank" className="text-sky-600 font-semibold underline">Privacy Policy</a> and <a href="/disclaimer" target="_blank" className="text-sky-600 font-semibold underline">Disclaimer</a>. I confirm the payment details are genuine.</span></label>
                      <button type="submit" disabled={isSubmittingProof || !transactionId || !screenshotFile || !agreeTerms} className="flex w-full items-center justify-center gap-2 py-3 bg-sky-700 text-white font-bold rounded-xl disabled:bg-slate-300">
                        {isSubmittingProof ? <><Loader2 className="w-5 h-5 animate-spin" /> Submitting...</> : "Submit for Approval"}
                      </button>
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