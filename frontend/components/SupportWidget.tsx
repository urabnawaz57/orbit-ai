"use client";
import React, { useState, useRef, useEffect } from "react";
import { MessageCircle, X, Send, Image as ImageIcon, Mic } from "lucide-react";
import { useUser } from "@/context/UserContext";

interface ChatMessage { id: string; sender: "user" | "support"; text: string; image?: string | null; time: string; rawTime: number; }

export default function SupportWidget() {
  const { user } = useUser();
  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [inputText, setInputText] = useState("");
  const [attachedImage, setAttachedImage] = useState<string | null>(null);
  const [unreadCount, setUnreadCount] = useState(0);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => { if (messagesEndRef.current && isOpen) messagesEndRef.current.scrollIntoView({ behavior: "smooth" }); }, [messages, isOpen]);

  const syncMessages = () => {
    const tickets = JSON.parse(localStorage.getItem("orbit_support_tickets") || "[]").filter((t: any) => t.userEmail === user.email);
    const replies = JSON.parse(localStorage.getItem("orbit_support_replies") || "[]").filter((r: any) => r.userEmail === user.email);
    const all = [...tickets.map((t: any) => ({ id: t.id, sender: "user", text: t.message, image: t.image, time: new Date(t.time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }), rawTime: new Date(t.time).getTime() })), ...replies.map((r: any) => ({ id: r.id, sender: "support", text: r.message, image: r.image, time: new Date(r.time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }), rawTime: new Date(r.time).getTime() }))].sort((a, b) => a.rawTime - b.rawTime);
    setMessages(all as any);
    if (!isOpen) {
      const lastRead = parseInt(localStorage.getItem(`orbit_last_read_${user.email}`) || "0", 10);
      setUnreadCount(all.filter(m => m.sender === 'support' && m.rawTime > lastRead).length);
    }
  };

  useEffect(() => { syncMessages(); const int = setInterval(syncMessages, 3000); window.addEventListener('storage', syncMessages); return () => { clearInterval(int); window.removeEventListener('storage', syncMessages); }; }, [user.email, isOpen]);

  const handleToggleOpen = () => { if (!isOpen) { setUnreadCount(0); localStorage.setItem(`orbit_last_read_${user.email}`, Date.now().toString()); } setIsOpen(!isOpen); };

  const handleSendMessage = (e: React.FormEvent) => {
    e.preventDefault(); if (!inputText.trim() && !attachedImage) return;
    const newTicket = { id: "TICK-" + Date.now(), userName: user.name, userEmail: user.email, message: inputText, image: attachedImage, time: new Date().toISOString(), status: "Open" };
    localStorage.setItem("orbit_support_tickets", JSON.stringify([...JSON.parse(localStorage.getItem("orbit_support_tickets") || "[]"), newTicket]));
    setInputText(""); setAttachedImage(null); syncMessages();
  };

  return (
    <div className="fixed bottom-6 right-6 z-[9999] flex flex-col items-end">
      {isOpen && (
        <div className="bg-white w-[340px] sm:w-[380px] h-[500px] rounded-2xl shadow-2xl border flex flex-col overflow-hidden mb-4">
          <div className="bg-gradient-to-r from-sky-600 to-indigo-600 p-4 flex justify-between text-white"><div className="flex items-center gap-3"><div className="w-10 h-10 bg-white/20 rounded-full flex items-center justify-center"><MessageCircle className="w-6 h-6" /></div><div><h3 className="font-bold text-sm">FalcTrust Support</h3><p className="text-[10px] text-sky-100">Online</p></div></div><button onClick={handleToggleOpen}><X className="w-5 h-5" /></button></div>
          <div className="flex-1 bg-slate-50 p-4 overflow-y-auto space-y-4">{messages.map(msg => (<div key={msg.id} className={`flex flex-col ${msg.sender === "user" ? "items-end" : "items-start"}`}><div className={`max-w-[80%] p-3 rounded-2xl text-sm ${msg.sender === "user" ? "bg-sky-600 text-white rounded-tr-sm" : "bg-white text-slate-800 border rounded-tl-sm"}`}>{msg.image && <img src={msg.image} className="w-full rounded-lg mb-2 max-h-40 object-cover" />}{msg.text && <p>{msg.text}</p>}</div><span className="text-[10px] text-slate-400 mt-1">{msg.time}</span></div>))}<div ref={messagesEndRef} /></div>
          <form onSubmit={handleSendMessage} className="p-3 bg-white border-t flex items-center gap-2"><input type="file" ref={fileInputRef} className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) { const r = new FileReader(); r.onloadend = () => setAttachedImage(r.result as string); r.readAsDataURL(f); } }} /><button type="button" onClick={() => fileInputRef.current?.click()}><ImageIcon className="w-5 h-5 text-slate-400" /></button><input type="text" value={inputText} onChange={(e) => setInputText(e.target.value)} placeholder="Type message..." className="flex-1 px-3 py-2 bg-slate-50 border rounded-full text-sm outline-none" /><button type="submit" disabled={!inputText.trim() && !attachedImage} className="p-2 bg-sky-600 text-white rounded-full"><Send className="w-4 h-4" /></button></form>
        </div>
      )}
      <button onClick={handleToggleOpen} className="relative w-14 h-14 bg-gradient-to-r from-sky-500 to-indigo-500 rounded-full flex items-center justify-center text-white shadow-lg">{isOpen ? <X className="w-6 h-6" /> : <MessageCircle className="w-7 h-7" />}{unreadCount > 0 && !isOpen && (<span className="absolute -top-1 -right-1 w-6 h-6 bg-rose-500 rounded-full border-2 border-white flex items-center justify-center text-xs font-bold">{unreadCount}</span>)}</button>
    </div>
  );
}
