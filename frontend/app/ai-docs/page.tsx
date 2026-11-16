'use client';
import { useState } from 'react';
import { FileText, Package, Ship, UploadCloud, CheckCircle2 } from 'lucide-react';
export default function AiDocsPage() {
  const [invoiceFile, setInvoiceFile] = useState<string | null>(null);
  const [plFile, setPlFile] = useState<string | null>(null);
  const [blFile, setBlFile] = useState<string | null>(null);
  const UploadBox = ({ title, icon: Icon, file, setFile }: any) => (
    <div className="bg-white p-6 rounded-2xl border-2 border-dashed border-slate-200 hover:border-sky-400 flex flex-col items-center justify-center text-center relative group h-40 md:h-64">
      <input type="file" className="absolute inset-0 w-full h-full opacity-0 cursor-pointer" onChange={(e) => e.target.files && setFile(e.target.files[0].name)} />
      {file ? (<><CheckCircle2 size={40} className="text-emerald-500 mb-3" /><p className="font-bold text-sm truncate w-full">{file}</p></>) : (<><Icon size={24} className="text-slate-400 mb-2" /><h3 className="font-bold text-sm md:text-lg">{title}</h3><p className="text-xs text-slate-400">Click or drag</p></>)}
    </div>
  );
  return (
    <div className="max-w-4xl mx-auto p-4 md:p-8 space-y-6">
      <div className="text-center"><h1 className="text-2xl md:text-3xl font-extrabold">Upload Documents</h1></div>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <UploadBox title="Commercial Invoice" icon={FileText} file={invoiceFile} setFile={setInvoiceFile} />
        <UploadBox title="Packing List" icon={Package} file={plFile} setFile={setPlFile} />
        <UploadBox title="Bill of Lading" icon={Ship} file={blFile} setFile={setBlFile} />
      </div>
      <button className="w-full bg-sky-600 text-white font-bold py-3 rounded-xl flex justify-center gap-2" disabled={!invoiceFile || !plFile || !blFile}><UploadCloud size={20} /> Process</button>
    </div>
  );
}
