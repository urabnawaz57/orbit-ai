"use client";

import React, { useState, useRef, useEffect } from "react";
import { MessageCircle, X, Send, Image as ImageIcon, Mic } from "lucide-react";
import { useUser } from "@/context/UserContext";

interface ChatMessage {
  id: string;
  sender: "user" | "support";
  text: string;
  image?: string | null;
  time: string;
  rawTime: number;
}

export default function SupportWidget() {
  const { user } = useUser();
  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [inputText, setInputText] = useState("");
  const [attachedImage, setAttachedImage] = useState<string | null>(null);
  const [unreadCount, setUnreadCount] = useState(0);
  
  const fileInputRef = useRef<HTMLInputElement>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  // 1. Auto-scroll to bottom
  useEffect(() => {
    if (messagesEndRef.current && isOpen) {
      messagesEndRef.current.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, isOpen]);

  // 2. Sync Messages and Calculate Unread Badge (Bulletproof Logic)
  const syncMessages = () => {
    // Read user's sent messages (Tickets) and Admin's replies
    const tickets = JSON.parse(localStorage.getItem("orbit_support_tickets") || "[]").filter((t: any) => t.userEmail === user.email);
    const replies = JSON.parse(localStorage.getItem("orbit_support_replies") || "[]").filter((r: any) => r.userEmail === user.email);

    // Combine and format
    const allMessages: ChatMessage[] = [
      ...tickets.map((t: any) => ({
        id: t.id,
        sender: "user" as const,
        text: t.message,
        image: t.image,
        time: new Date(t.time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        rawTime: new Date(t.time).getTime()
      })),
      ...replies.map((r: any) => ({
        id: r.id,
        sender: "support" as const,
        text: r.message,
        image: r.image,
        time: new Date(r.time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        rawTime: new Date(r.time).getTime()
      }))
    ].sort((a, b) => a.rawTime - b.rawTime);

    setMessages(allMessages);

    // Calculate Unread Badge
    if (!isOpen) {
      const lastReadTime = parseInt(localStorage.getItem(`orbit_last_read_${user.email}`) || "0", 10);
      const unread = allMessages.filter(m => m.sender === 'support' && m.rawTime > lastReadTime).length;
      setUnreadCount(unread);
    }
  };

  useEffect(() => {
    syncMessages(); // Initial load
    const interval = setInterval(syncMessages, 3000); // Poll every 3s for new replies
    window.addEventListener('storage', syncMessages); // Listen to cross-tab updates
    
    return () => {
      clearInterval(interval);
      window.removeEventListener('storage', syncMessages);
    };
  }, [user.email, isOpen]); // Re-run if open state changes to ensure correct unread count

  // 3. Handle Chat Open/Close (Clears Badge)
  const handleToggleOpen = () => {
    if (!isOpen) {
      setUnreadCount(0); // Clear immediately
      localStorage.setItem(`orbit_last_read_${user.email}`, Date.now().toString()); // Save read time
    }
    setIsOpen(!isOpen);
  };

  const handleImageUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onloadend = () => setAttachedImage(reader.result as string);
    reader.readAsDataURL(file);
  };

  const handleSendMessage = (e: React.FormEvent) => {
    e.preventDefault();
    if (!inputText.trim() && !attachedImage) return;

    const newTicket = {
      id: "TICK-" + Date.now(),
      userName: user.name,
      userEmail: user.email,
      message: inputText,
      image: attachedImage,
      time: new Date().toISOString(),
      status: "Open"
    };

    // Save to tickets (Admin Panel reads this)
    const existingTickets = JSON.parse(localStorage.getItem("orbit_support_tickets") || "[]");
    localStorage.setItem("orbit_support_tickets", JSON.stringify([...existingTickets, newTicket]));

    setInputText("");
    setAttachedImage(null);
    syncMessages(); // Refresh UI instantly
  };

  return (
    <div className="fixed bottom-6 right-6 z-[9999] flex flex-col items-end pointer-events-auto">
      
      {/* Chat Window */}
      {isOpen && (
        <div className="bg-white w-[340px] sm:w-[380px] h-[500px] rounded-2xl shadow-2xl border border-slate-200 mb-4 flex flex-col overflow-hidden animate-in slide-in-from-bottom-5 fade-in duration-200">
          
          {/* Header */}
          <div className="bg-gradient-to-r from-sky-600 to-indigo-600 p-4 flex justify-between items-center text-white shrink-0">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 bg-white/20 rounded-full flex items-center justify-center backdrop-blur-sm">
                <MessageCircle className="w-6 h-6 text-white" />
              </div>
              <div>
                <h3 className="font-bold text-sm">Orbit AI Support</h3>
                <p className="text-[10px] text-sky-100 flex items-center gap-1">
                  <span className="w-1.5 h-1.5 bg-emerald-400 rounded-full animate-pulse"></span> Online
                </p>
              </div>
            </div>
            <button onClick={handleToggleOpen} className="p-1.5 hover:bg-white/20 rounded-lg transition-colors">
              <X className="w-5 h-5" />
            </button>
          </div>

          {/* Chat Body */}
          <div className="flex-1 bg-slate-50 p-4 overflow-y-auto space-y-4">
            {messages.length === 0 && (
               <div className="text-center text-slate-400 mt-10 text-sm">No messages yet. Send us a message!</div>
            )}
            {messages.map((msg) => (
              <div key={msg.id} className={`flex flex-col ${msg.sender === "user" ? "items-end" : "items-start"}`}>
                <div className={`max-w-[80%] p-3 rounded-2xl text-sm ${msg.sender === "user" ? "bg-sky-600 text-white rounded-tr-sm" : "bg-white text-slate-800 border border-slate-200 rounded-tl-sm shadow-sm"}`}>
                  {msg.image && (
                    <img src={msg.image} alt="Attachment" className="w-full h-auto rounded-lg mb-2 object-cover max-h-40" />
                  )}
                  {msg.text && <p>{msg.text}</p>}
                </div>
                <span className="text-[10px] text-slate-400 mt-1">{msg.time}</span>
              </div>
            ))}
            <div ref={messagesEndRef} />
          </div>

          {/* Image Preview */}
          {attachedImage && (
            <div className="px-4 py-2 bg-slate-100 border-t border-slate-200 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <ImageIcon className="w-4 h-4 text-sky-600" />
                <span className="text-xs font-bold text-slate-700">Image attached</span>
              </div>
              <button onClick={() => setAttachedImage(null)} className="text-rose-500 hover:bg-rose-50 p-1 rounded">
                <X className="w-4 h-4" />
              </button>
            </div>
          )}

          {/* Input Area */}
          <form onSubmit={handleSendMessage} className="p-3 bg-white border-t border-slate-200 flex items-center gap-2 shrink-0">
            <input type="file" accept="image/*" ref={fileInputRef} onChange={handleImageUpload} className="hidden" />
            <button type="button" onClick={() => fileInputRef.current?.click()} className="p-2 text-slate-400 hover:text-sky-600 hover:bg-sky-50 rounded-full transition-colors">
              <ImageIcon className="w-5 h-5" />
            </button>
            <button type="button" className="p-2 text-slate-400 hover:text-sky-600 hover:bg-sky-50 rounded-full transition-colors">
              <Mic className="w-5 h-5" />
            </button>
            <input 
              type="text" 
              value={inputText} 
              onChange={(e) => setInputText(e.target.value)}
              placeholder="Type your message..." 
              className="flex-1 px-4 py-2.5 bg-slate-50 border border-slate-200 rounded-full text-sm focus:outline-none focus:ring-2 focus:ring-sky-500"
            />
            <button type="submit" disabled={!inputText.trim() && !attachedImage} className="p-2.5 bg-sky-600 hover:bg-sky-700 disabled:bg-slate-300 text-white rounded-full transition-colors shadow-sm">
              <Send className="w-4 h-4 -ml-0.5" />
            </button>
          </form>
        </div>
      )}

      {/* Floating Button with Badge */}
      <button 
        onClick={handleToggleOpen}
        className="relative w-14 h-14 bg-gradient-to-r from-sky-500 to-indigo-500 rounded-full flex items-center justify-center text-white shadow-lg hover:shadow-xl hover:scale-105 transition-all duration-300 group"
      >
        {isOpen ? <X className="w-6 h-6" /> : <MessageCircle className="w-7 h-7 group-hover:animate-bounce" />}
        
        {/* UNREAD BADGE */}
        {unreadCount > 0 && !isOpen && (
          <span className="absolute -top-1 -right-1 w-6 h-6 bg-rose-500 rounded-full border-2 border-white flex items-center justify-center text-xs font-bold text-white shadow-sm animate-in zoom-in">
            {unreadCount > 9 ? "9+" : unreadCount}
          </span>
        )}
      </button>
    </div>
  );
}
