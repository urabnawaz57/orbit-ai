'use client';

import { useState, useEffect, useRef } from 'react';
import { Send, User, Image as ImageIcon, X, MessageCircle } from 'lucide-react';

interface Ticket {
  id: string;
  userName: string;
  userEmail: string;
  message: string;
  image?: string;
  time: string;
  status: 'read' | 'unread';
}

interface Reply {
  id: string;
  userEmail: string;
  message: string;
  time: string;
}

export default function AdminSupportChat() {
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [replies, setReplies] = useState<Reply[]>([]);
  const [selectedUser, setSelectedUser] = useState<string | null>(null);
  const [replyText, setReplyText] = useState('');
  const [zoomedImage, setZoomedImage] = useState<string | null>(null);
  
  const chatEndRef = useRef<HTMLDivElement>(null);

  // Load Data from LocalStorage
  const loadData = () => {
    const savedTickets = JSON.parse(localStorage.getItem('orbit_support_tickets') || '[]');
    const savedReplies = JSON.parse(localStorage.getItem('orbit_support_replies') || '[]');
    setTickets(savedTickets);
    setReplies(savedReplies);
  };

  useEffect(() => {
    loadData();
    // Optional: Poll every 3 seconds to check for new messages from users
    const interval = setInterval(loadData, 3000); 
    return () => clearInterval(interval);
  }, []);

  // Auto-scroll to bottom of chat
  useEffect(() => {
    if (chatEndRef.current) {
      chatEndRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [selectedUser, tickets, replies]);

  // Group Tickets by User Email
  const usersList = Array.from(new Set(tickets.map(t => t.userEmail))).map(email => {
    const userTickets = tickets.filter(t => t.userEmail === email);
    const lastTicket = userTickets[userTickets.length - 1];
    const hasUnread = userTickets.some(t => t.status === 'unread');
    return {
      email,
      name: lastTicket.userName,
      hasUnread,
      lastMessage: lastTicket.message,
      time: lastTicket.time
    };
  }).sort((a, b) => new Date(b.time).getTime() - new Date(a.time).getTime());

  // Mark messages as read when user is selected
  const handleSelectUser = (email: string) => {
    setSelectedUser(email);
    const updatedTickets = tickets.map(t => t.userEmail === email ? { ...t, status: 'read' as const } : t);
    setTickets(updatedTickets);
    localStorage.setItem('orbit_support_tickets', JSON.stringify(updatedTickets));
  };

  // Send Reply logic
  const handleSendReply = (e: React.FormEvent) => {
    e.preventDefault();
    if (!replyText.trim() || !selectedUser) return;

    const newReply: Reply = {
      id: Date.now().toString(),
      userEmail: selectedUser,
      message: replyText.trim(),
      time: new Date().toISOString()
    };

    const updatedReplies = [...replies, newReply];
    setReplies(updatedReplies);
    localStorage.setItem('orbit_support_replies', JSON.stringify(updatedReplies));
    setReplyText('');
  };

  // Combine and sort messages for the active chat window
  const currentChat = selectedUser ? [
    ...tickets.filter(t => t.userEmail === selectedUser).map(t => ({ ...t, type: 'ticket' })),
    ...replies.filter(r => r.userEmail === selectedUser).map(r => ({ ...r, type: 'reply' }))
  ].sort((a, b) => new Date(a.time).getTime() - new Date(b.time).getTime()) : [];

  return (
    <div className="flex h-[calc(100vh-200px)] bg-zinc-900 border border-zinc-800 rounded-2xl overflow-hidden animate-in fade-in">
      
      {/* LEFT SIDE: Users List */}
      <div className="w-1/3 border-r border-zinc-800 flex flex-col bg-zinc-950/50">
        <div className="p-4 border-b border-zinc-800 bg-zinc-900">
          <h3 className="font-bold text-white flex items-center gap-2">
            <MessageCircle size={18} className="text-emerald-400" /> Support Tickets
          </h3>
        </div>
        <div className="flex-1 overflow-y-auto">
          {usersList.length === 0 ? (
            <p className="text-zinc-500 text-center mt-10 text-sm">No support tickets yet.</p>
          ) : usersList.map((user) => (
            <button
              key={user.email}
              onClick={() => handleSelectUser(user.email)}
              className={`w-full text-left p-4 border-b border-zinc-800/50 hover:bg-zinc-800 transition-colors flex items-start gap-3 ${selectedUser === user.email ? 'bg-zinc-800 border-l-4 border-l-emerald-500' : ''}`}
            >
              <div className="w-10 h-10 rounded-full bg-zinc-700 flex items-center justify-center shrink-0 relative">
                <User size={20} className="text-zinc-400" />
                {user.hasUnread && <span className="absolute top-0 right-0 w-3 h-3 bg-red-500 rounded-full border-2 border-zinc-900"></span>}
              </div>
              <div className="flex-1 min-w-0">
                <div className="flex justify-between items-center mb-1">
                  <p className="text-sm font-bold text-white truncate">{user.name}</p>
                  <span className="text-[10px] text-zinc-500">{new Date(user.time).toLocaleTimeString([], {hour: '2-digit', minute:'2-digit'})}</span>
                </div>
                <p className="text-xs text-zinc-400 truncate">{user.lastMessage}</p>
              </div>
            </button>
          ))}
        </div>
      </div>

      {/* RIGHT SIDE: Chat Window */}
      <div className="w-2/3 flex flex-col bg-zinc-900">
        {selectedUser ? (
          <>
            {/* Chat Header */}
            <div className="p-4 border-b border-zinc-800 bg-zinc-950 flex justify-between items-center">
              <div>
                <h4 className="font-bold text-white">{usersList.find(u => u.email === selectedUser)?.name}</h4>
                <p className="text-xs text-zinc-500">{selectedUser}</p>
              </div>
            </div>

            {/* Chat Messages */}
            <div className="flex-1 overflow-y-auto p-6 space-y-4 bg-[url('https://www.transparenttextures.com/patterns/dark-matter.png')]">
              {currentChat.map((msg: any, idx) => {
                const isAdmin = msg.type === 'reply';
                return (
                  <div key={idx} className={`flex ${isAdmin ? 'justify-end' : 'justify-start'}`}>
                    <div className={`max-w-[70%] rounded-2xl p-4 ${isAdmin ? 'bg-emerald-600 text-white rounded-br-none' : 'bg-zinc-800 text-zinc-200 rounded-bl-none border border-zinc-700'}`}>
                      
                      {/* Image attachment */}
                      {msg.image && (
                        <div className="mb-3">
                          <img 
                            src={msg.image} 
                            alt="Attachment" 
                            className="max-w-full h-auto rounded-lg cursor-pointer hover:opacity-80 transition-opacity border border-white/20" 
                            onClick={() => setZoomedImage(msg.image)}
                          />
                        </div>
                      )}
                      
                      <p className="text-sm whitespace-pre-wrap">{msg.message}</p>
                      <p className={`text-[10px] mt-2 text-right ${isAdmin ? 'text-emerald-200' : 'text-zinc-500'}`}>
                        {new Date(msg.time).toLocaleTimeString([], {hour: '2-digit', minute:'2-digit'})}
                      </p>
                    </div>
                  </div>
                );
              })}
              <div ref={chatEndRef} />
            </div>

            {/* Reply Box */}
            <form onSubmit={handleSendReply} className="p-4 border-t border-zinc-800 bg-zinc-950 flex gap-3">
              <input
                type="text"
                value={replyText}
                onChange={(e) => setReplyText(e.target.value)}
                placeholder="Type your reply here..."
                className="flex-1 bg-zinc-900 border border-zinc-700 rounded-xl px-4 py-3 text-sm text-white focus:outline-none focus:border-emerald-500 transition-colors"
              />
              <button 
                type="submit" 
                disabled={!replyText.trim()}
                className="bg-emerald-500 hover:bg-emerald-400 text-black px-6 py-3 rounded-xl font-bold transition-colors disabled:opacity-50 flex items-center gap-2"
              >
                <Send size={18} /> Send
              </button>
            </form>
          </>
        ) : (
          <div className="flex-1 flex flex-col items-center justify-center text-zinc-500">
            <MessageCircle size={64} className="mb-4 opacity-20" />
            <p>Select a ticket to view the conversation</p>
          </div>
        )}
      </div>

      {/* IMAGE ZOOM MODAL */}
      {zoomedImage && (
        <div className="fixed inset-0 z-[100000] bg-black/90 flex items-center justify-center p-4" onClick={() => setZoomedImage(null)}>
          <button className="absolute top-6 right-6 text-white bg-zinc-800 p-2 rounded-full hover:bg-zinc-700">
            <X size={24} />
          </button>
          <img src={zoomedImage} alt="Zoomed" className="max-w-full max-h-[90vh] rounded-xl shadow-2xl" />
        </div>
      )}
    </div>
  );
}
