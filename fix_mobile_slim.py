from pathlib import Path
R = Path(__file__).resolve().parent
p = R/"frontend/app/ai-docs/page.tsx"
t = p.read_text(encoding="utf-8")
log = []
def sub(old, new, label):
    global t
    if old in t:
        t = t.replace(old, new, 1); log.append("OK   " + label)
    else:
        log.append("MISS " + label)

sub('relative flex flex-col items-center justify-center p-8 rounded-xl border-2 border-dashed transition-all duration-200',
    'relative flex flex-row sm:flex-col items-center gap-3 sm:gap-0 justify-start sm:justify-center p-3 sm:p-8 rounded-xl border-2 border-dashed transition-all duration-200',
    "box: slim row on mobile, same box on desktop")

sub('''      <div className={`p-4 rounded-full mb-4 transition-colors ${isActive ? "bg-sky-100 text-sky-600" : "bg-slate-100 text-slate-500"}`}>
        <Icon size={32} />
      </div>
      <h3 className="text-sm font-bold text-slate-700 text-center mb-1">{title}</h3>
      <p className="text-xs text-slate-500 text-center">Click or drag file here</p>
      <p className="text-[10px] text-slate-400 mt-2 text-center uppercase tracking-wider">PDF, JPG, PNG (Max 10MB)</p>''',
'''      <div className={`p-2 sm:p-4 rounded-full shrink-0 sm:mb-4 transition-colors ${isActive ? "bg-sky-100 text-sky-600" : "bg-slate-100 text-slate-500"}`}>
        <Icon size={32} className="w-5 h-5 sm:w-8 sm:h-8" />
      </div>
      <div className="min-w-0 flex-1 sm:flex-none text-left sm:text-center">
        <h3 className="text-sm font-bold text-slate-700 truncate sm:mb-1">{title}</h3>
        <p className="hidden sm:block text-xs text-slate-500 text-center">Click or drag file here</p>
        <p className="hidden sm:block text-[10px] text-slate-400 mt-2 text-center uppercase tracking-wider">PDF, JPG, PNG (Max 10MB)</p>
        <p className="sm:hidden text-[10px] text-slate-400 uppercase tracking-wider">PDF / JPG / PNG - 10MB</p>
      </div>''', "empty state: slim strip on mobile")

sub('''      <div className="w-full flex flex-col items-center z-20 pointer-events-none">
        <div className="p-4 rounded-full mb-4 bg-emerald-100 text-emerald-600">
          <CheckCircle2 size={32} />
        </div>
        <h3 className="text-sm font-bold text-slate-800 text-center mb-1 truncate w-full px-4">{file.name}</h3>
        <p className="text-xs text-emerald-600 font-medium">Ready for analysis</p>''',
'''      <div className="w-full flex flex-row sm:flex-col items-center gap-2 sm:gap-0 z-20 pointer-events-none">
        <div className="p-2 sm:p-4 rounded-full shrink-0 sm:mb-4 bg-emerald-100 text-emerald-600">
          <CheckCircle2 size={32} className="w-5 h-5 sm:w-8 sm:h-8" />
        </div>
        <div className="min-w-0 flex-1 text-left sm:text-center">
          <h3 className="text-sm font-bold text-slate-800 truncate sm:mb-1">{file.name}</h3>
          <p className="text-xs text-emerald-600 font-medium">Ready for analysis</p>
        </div>''', "filled state: slim strip on mobile")

sub('className="mt-4 px-4 py-1.5 text-xs font-semibold text-rose-600 bg-rose-50 hover:bg-rose-100 rounded-full transition-colors flex items-center gap-1 pointer-events-auto"',
    'className="px-3 py-1.5 text-xs font-semibold text-rose-600 bg-rose-50 hover:bg-rose-100 rounded-full transition-colors flex items-center gap-1 pointer-events-auto shrink-0"',
    "Remove button compact + inline on mobile")

sub('<div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">',
    '<div className="grid grid-cols-1 md:grid-cols-3 gap-3 sm:gap-6 mb-8">',
    "grid gap tighter on mobile")

sub('<div className="min-h-screen bg-slate-50 py-12 px-4 sm:px-6 lg:px-8">',
    '<div className="min-h-screen bg-slate-50 py-6 sm:py-12 px-4 sm:px-6 lg:px-8">',
    "page top padding reduced on mobile")

sub('<div className="mb-8 text-center sm:text-left">',
    '<div className="mb-5 sm:mb-8 text-center sm:text-left">',
    "header margin reduced on mobile")

sub('<div className="p-6 sm:p-8">',
    '<div className="p-4 sm:p-8">',
    "card padding reduced on mobile")

p.write_text(t, encoding="utf-8")
print("\n".join(log))
print("WROTE", p)
