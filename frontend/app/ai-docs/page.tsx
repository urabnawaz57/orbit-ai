'use client';
import { useState } from 'react';

export default function AIDocsPage() {
  const [files, setFiles] = useState({ invoice: null, packing: null, bl: null });

  const handleFileChange = (e: any, type: string) => {
    setFiles({ ...files, [type]: e.target.files[0] });
  };

  return (
    <div className="min-h-screen bg-gray-50 flex flex-col items-center py-6 px-4 w-full">
      <div className="w-full max-w-6xl">
        <h1 className="text-2xl md:text-3xl font-bold text-gray-800 mb-2 text-center md:text-left">AI Document Analysis</h1>
        <p className="text-gray-500 mb-6 text-center md:text-left text-sm md:text-base">Upload your commercial documents.</p>

        {/* Grid: 1 col on mobile, 3 cols on desktop */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 md:gap-6">
          
          <label className="flex flex-col items-center justify-center p-4 bg-white border-2 border-dashed border-gray-300 rounded-2xl cursor-pointer h-40 md:h-64 w-full">
            <span className="text-4xl md:text-5xl mb-2">📄</span>
            <span className="text-base font-semibold text-gray-700">Commercial Invoice</span>
            <span className="text-xs text-gray-400 mt-1 text-center">Click or drag PDF (MAX 10MB)</span>
            <input type="file" className="hidden" onChange={(e) => handleFileChange(e, 'invoice')} accept=".pdf" />
            {files.invoice && <span className="text-sm text-green-600 mt-2 font-medium">✓ Uploaded</span>}
          </label>

          <label className="flex flex-col items-center justify-center p-4 bg-white border-2 border-dashed border-gray-300 rounded-2xl cursor-pointer h-40 md:h-64 w-full">
            <span className="text-4xl md:text-5xl mb-2">📦</span>
            <span className="text-base font-semibold text-gray-700">Packing List</span>
            <span className="text-xs text-gray-400 mt-1 text-center">Click or drag PDF (MAX 10MB)</span>
            <input type="file" className="hidden" onChange={(e) => handleFileChange(e, 'packing')} accept=".pdf" />
            {files.packing && <span className="text-sm text-green-600 mt-2 font-medium">✓ Uploaded</span>}
          </label>

          <label className="flex flex-col items-center justify-center p-4 bg-white border-2 border-dashed border-gray-300 rounded-2xl cursor-pointer h-40 md:h-64 w-full">
            <span className="text-4xl md:text-5xl mb-2">🚢</span>
            <span className="text-base font-semibold text-gray-700">Bill of Lading</span>
            <span className="text-xs text-gray-400 mt-1 text-center">Click or drag PDF (MAX 10MB)</span>
            <input type="file" className="hidden" onChange={(e) => handleFileChange(e, 'bl')} accept=".pdf" />
            {files.bl && <span className="text-sm text-green-600 mt-2 font-medium">✓ Uploaded</span>}
          </label>

        </div>

        <div className="mt-8 flex justify-center md:justify-end w-full">
          <button className="bg-blue-600 hover:bg-blue-700 text-white font-bold py-3 px-8 rounded-xl shadow-lg w-full md:w-auto">
            Start Analysis
          </button>
        </div>
      </div>
    </div>
  );
}
