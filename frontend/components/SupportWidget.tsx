"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { Image as ImageIcon, MessageCircle, Send, X } from "lucide-react";
import { createBrowserClient } from "@supabase/ssr";
import { useUser } from "@/context/UserContext";

interface ChatMessage {
  id: string;
  sender: "user" | "admin";
  body: string;
  attachment_url?: string | null;
  created_at: string;
}

const QUICK_ISSUES = [
  "Payment approval pending",
  "Report verification question",
  "Credit balance inquiry",
];
const backendUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const supabase = () =>
  createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);

export default function SupportWidget() {
  const { user } = useUser();
  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [inputText, setInputText] = useState("");
  const [attachedImage, setAttachedImage] = useState<File | null>(null);
  const [unreadCount, setUnreadCount] = useState(0);
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const syncMessages = useCallback(async () => {
    if (!user.id) return;
    try {
      const { data: { session } } = await supabase().auth.getSession();
      if (!session?.access_token) return;
      const response = await fetch(`${backendUrl}/api/engagement/support/mine`, {
        headers: { Authorization: `Bearer ${session.access_token}` },
      });
      if (!response.ok) throw new Error("Could not refresh support messages.");
      const threads = (await response.json()).threads || [];
      const all = threads.flatMap((thread: any) => thread.messages || [])
        .sort((a: ChatMessage, b: ChatMessage) => Date.parse(a.created_at) - Date.parse(b.created_at));
      setMessages(all);
      setUnreadCount(isOpen ? 0 : threads.reduce((sum: number, t: any) => sum + (t.unread_user || 0), 0));
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not refresh support messages.");
    }
  }, [user.id, isOpen]);

  useEffect(() => {
    void syncMessages();
    const timer = window.setInterval(() => void syncMessages(), 5000);
    return () => window.clearInterval(timer);
  }, [syncMessages]);

  useEffect(() => {
    if (isOpen) messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isOpen]);

  const handleSendMessage = async (event: React.FormEvent) => {
    event.preventDefault();
    if ((!inputText.trim() && !attachedImage) || sending) return;
    setSending(true);
    setError("");
    try {
      const { data: { session } } = await supabase().auth.getSession();
      if (!session?.access_token) throw new Error("Sign in again to contact support.");
      const body = new FormData();
      body.set("body", inputText.trim());
      body.set("subject", "Customer support");
      if (attachedImage) body.set("attachment", attachedImage, attachedImage.name);
      const response = await fetch(`${backendUrl}/api/engagement/support/message`, {
        method: "POST",
        headers: { Authorization: `Bearer ${session.access_token}` },
        body,
      });
      if (!response.ok) {
        const result = await response.json().catch(() => ({}));
        throw new Error(result.detail || "Could not send support message.");
      }
      setInputText("");
      setAttachedImage(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
      await syncMessages();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send support message.");
    } finally {
      setSending(false);
    }
  };

  const openSupport = async () => {
    setIsOpen(true);
    if (!user.id) return;
    try {
      const { data: { session } } = await supabase().auth.getSession();
      if (session?.access_token) {
        await fetch(`${backendUrl}/api/engagement/support/read`, {
          method: "POST", headers: { Authorization: `Bearer ${session.access_token}` },
        });
      }
      setUnreadCount(0);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not mark support replies as read.");
    }
  };

  return (
    <div className="fixed bottom-6 right-6 z-[9999] flex flex-col items-end">
      {isOpen && (
        <div className="mb-4 flex h-[min(500px,75vh)] w-[min(380px,calc(100vw-2rem))] flex-col overflow-hidden rounded-2xl border bg-white shadow-2xl">
          <div className="flex justify-between bg-gradient-to-r from-sky-600 to-indigo-600 p-4 text-white">
            <div className="flex items-center gap-3">
              <MessageCircle className="h-6 w-6" />
              <div><h3 className="text-sm font-bold">FalcTrust Support</h3><p className="text-[10px] text-sky-100">Replies sync across your devices</p></div>
            </div>
            <button type="button" onClick={() => setIsOpen(false)} aria-label="Close support"><X className="h-5 w-5" /></button>
          </div>
          <div className="flex-1 space-y-3 overflow-y-auto bg-slate-50 p-4">
            {!messages.length && <div className="flex flex-wrap gap-2">{QUICK_ISSUES.map(issue => (
              <button key={issue} type="button" onClick={() => setInputText(issue)}
                className="rounded-full border border-sky-200 bg-white px-3 py-2 text-left text-xs font-semibold text-sky-800 hover:bg-sky-50">{issue}</button>
            ))}</div>}
            {messages.map(message => (
              <div key={message.id} className={`flex flex-col ${message.sender === "user" ? "items-end" : "items-start"}`}>
                <div className={`max-w-[85%] rounded-2xl p-3 text-sm ${message.sender === "user" ? "rounded-tr-sm bg-sky-600 text-white" : "rounded-tl-sm border bg-white text-slate-800"}`}>
                  {message.attachment_url && <a href={message.attachment_url} target="_blank" rel="noreferrer"><img src={message.attachment_url} alt="Support attachment" className="mb-2 max-h-40 w-full rounded-lg object-cover" /></a>}
                  {message.body && <p className="whitespace-pre-wrap">{message.body}</p>}
                </div>
                <span className="mt-1 text-[10px] text-slate-400">{new Date(message.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
              </div>
            ))}
            {error && <p role="alert" className="text-xs font-medium text-rose-700">{error}</p>}
            <div ref={messagesEndRef} />
          </div>
          {attachedImage && <div className="border-t bg-white px-3 py-2 text-xs text-slate-600">{attachedImage.name} <button type="button" onClick={() => setAttachedImage(null)} className="ml-2 font-bold text-rose-600">Remove</button></div>}
          <form onSubmit={handleSendMessage} className="flex items-center gap-2 border-t bg-white p-3">
            <input ref={fileInputRef} type="file" accept="image/png,image/jpeg,image/webp" className="hidden" onChange={event => {
              const file = event.target.files?.[0];
              if (file && file.size <= 5 * 1024 * 1024) setAttachedImage(file);
              else if (file) setError("Choose a PNG, JPEG or WebP image under 5 MB.");
            }} />
            <button type="button" onClick={() => fileInputRef.current?.click()} aria-label="Attach image"><ImageIcon className="h-5 w-5 text-slate-500" /></button>
            <input type="text" value={inputText} onChange={event => setInputText(event.target.value)} placeholder="Type a message..."
              className="min-w-0 flex-1 rounded-full border bg-slate-50 px-3 py-2 text-sm outline-none focus:border-sky-500" />
            <button type="submit" disabled={sending || (!inputText.trim() && !attachedImage)} aria-label="Send message"
              className="rounded-full bg-sky-600 p-2 text-white disabled:bg-slate-300"><Send className="h-4 w-4" /></button>
          </form>
        </div>
      )}
      <button type="button" onClick={() => isOpen ? setIsOpen(false) : void openSupport()} aria-label="Toggle support"
        className="relative flex h-14 w-14 items-center justify-center rounded-full bg-gradient-to-r from-sky-500 to-indigo-500 text-white shadow-lg">
        {isOpen ? <X className="h-6 w-6" /> : <MessageCircle className="h-7 w-7" />}
        {unreadCount > 0 && !isOpen && <span className="absolute -right-1 -top-1 flex h-6 w-6 items-center justify-center rounded-full border-2 border-white bg-rose-500 text-xs font-bold">{unreadCount}</span>}
      </button>
    </div>
  );
}
