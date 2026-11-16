'use client';
import { useState } from 'react';
import { XCircle, AlertTriangle, CheckCircle2, Download, RefreshCw, ShieldAlert, Activity, FileText,  } from 'lucide-react';
import OrbitSpinner from '@/components/OrbitSpinner';

export default function CombinedAnalysisPanel({ data, onNewScan }: any) {
  const [activeTab, setActiveTab] = useState('compliance');
  const [isGeneratingPDF, setIsGeneratingPDF] = useState(false);

  const handleDownloadPDF = async () => {
    setIsGeneratingPDF(true);
    try {
      const token = localStorage.getItem('orbit_jwt');
      const response = await fetch(`http://localhost:8000/api/ai-trade-integration/report/${data?.scan_id}`, { headers: { 'Authorization': `Bearer ${token}` } });
      if (!response.ok) throw new Error("Failed");
      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a'); a.href = url; a.download = `Orbit_Report_${data?.scan_id}.pdf`; a.click();
      window.URL.revokeObjectURL(url);
    } catch (error) { alert("Error downloading PDF."); } finally { setIsGeneratingPDF(false); }
  };

  const isFailed = data?.status === 'FAILED';
  const bannerBg = isFailed ? 'bg-[#E11D48]' : data?.status === 'REVIEW' ? 'bg-amber-500' : 'bg-emerald-600';

  return (
    <div className="max-w-6xl mx-auto my-8 bg-white rounded-xl shadow-lg border border-slate-200">
      <div className={`${bannerBg} p-8 text-white flex justify-between items-center`}>
        <div className="flex items-center gap-5"><div className="p-3 bg-white/20 rounded-2xl">{isFailed ? <XCircle size={40} /> : <CheckCircle2 size={40} />}</div>
          <div><p className="text-white/80 text-xs font-bold uppercase">Status</p><h1 className="text-5xl font-extrabold">{data?.status}</h1></div></div>
        <div className="flex gap-4">
          <div className="bg-white/10 p-4 rounded-xl text-center"><p className="text-xs font-bold">Risk Score</p><p className="text-3xl font-extrabold">{data?.risk_score}/100</p></div>
          <button onClick={handleDownloadPDF} disabled={isGeneratingPDF} className="bg-white/20 hover:bg-white/30 px-6 py-4 rounded-xl flex items-center gap-2 font-bold">{isGeneratingPDF ? <OrbitSpinner size="sm" className="text-white" /> : <Download />} Download PDF</button>
          <button onClick={onNewScan} className="bg-black/20 hover:bg-black/30 px-6 py-4 rounded-xl font-bold flex gap-2"><RefreshCw /> New</button>
        </div>
      </div>
      <div className="p-8 bg-slate-50">
        <div className="grid grid-cols-3 gap-4 mb-8">
          <div className="bg-[#ecfdf5] p-5 rounded-xl text-center"><p className="text-[#047857] font-bold text-xs">PASSED</p><p className="text-4xl font-extrabold text-[#065f46]">{data?.counts?.passed || 0}</p></div>
          <div className="bg-[#fffbeb] p-5 rounded-xl text-center"><p className="text-[#b45309] font-bold text-xs">WARNINGS</p><p className="text-4xl font-extrabold text-[#92400e]">{data?.counts?.warnings || 0}</p></div>
          <div className="bg-[#fff1f2] p-5 rounded-xl text-center"><p className="text-[#be123c] font-bold text-xs">FAILURES</p><p className="text-4xl font-extrabold text-[#9f1239]">{data?.counts?.failures || 0}</p></div>
        </div>
      </div>
    </div>
  );
}

