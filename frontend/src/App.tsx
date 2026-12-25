import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Flame,
  LogOut,
  MapPin,
  Menu,
  MessageSquarePlus,
  Moon,
  ShieldCheck,
  ShoppingBag,
  Sparkles,
  Trash2,
  UserCog,
} from 'lucide-react';
import * as api from './api/client';
import { AuthScreen } from './components/AuthScreen';
import { CartPanel } from './components/CartPanel';
import { ChatPanel } from './components/ChatPanel';
import { LateNightDrawer } from './components/LateNightDrawer';
import { ProfileModal } from './components/ProfileModal';
import type {
  AuthResponse,
  Cart,
  ChatMemory,
  ChatMessage,
  ChatSessionSummary,
  Dish,
  Order,
  ToolCallTrace,
  UserProfile,
} from './types';
import { shouldSyncCart } from './utils/guardrails';

const TOKEN_KEY = 'twiggy_genie_jwt';

export const App: React.FC = () => {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem(TOKEN_KEY));
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [booting, setBooting] = useState<boolean>(() => Boolean(localStorage.getItem(TOKEN_KEY)));

  const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [memory, setMemory] = useState<ChatMemory | null>(null);
  const [sending, setSending] = useState(false);

  const [cart, setCart] = useState<Cart | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [rightTab, setRightTab] = useState<'cart' | 'orders'>('cart');

  const [showProfile, setShowProfile] = useState(false);
  const [showLateNight, setShowLateNight] = useState(false);
  const [lateNightMode, setLateNightMode] = useState(false);
  const [mobileLeftOpen, setMobileLeftOpen] = useState(false);
  const [mobileRightOpen, setMobileRightOpen] = useState(false);

  const [toast, setToast] = useState<{ tone: 'success' | 'error'; text: string } | null>(null);
  const streamAbortRef = useRef<AbortController | null>(null);

  const showToast = useCallback((tone: 'success' | 'error', text: string) => {
    setToast({ tone, text });
    window.setTimeout(() => {
      setToast((prev) => (prev?.text === text ? null : prev));
    }, 3600);
  }, []);

  // Apply Late-Night theme class on body
  useEffect(() => {
    document.body.classList.toggle('late-night-theme', lateNightMode);
    return () => {
      document.body.classList.remove('late-night-theme');
    };
  }, [lateNightMode]);

  const refreshCart = useCallback(async (tok: string) => {
    try {
      const c = await api.getCart(tok);
      setCart(c);
    } catch {
      // ignore transient errors
    }
  }, []);

  const refreshOrders = useCallback(async (tok: string) => {
    try {
      const res = await api.listOrders(tok);
      setOrders(res.orders);
    } catch {
      // ignore
    }
  }, []);

  const refreshSessionsAndMemory = useCallback(async (tok: string) => {
    try {
      const [s, m] = await Promise.all([api.listChatSessions(tok), api.getChatMemory(tok)]);
      setSessions(s);
      setMemory(m);
    } catch {
      // ignore
    }
  }, []);

  // Bootstrap authenticated session
  useEffect(() => {
    if (!token) {
      setBooting(false);
      return;
    }
    let alive = true;
    setBooting(true);
    Promise.all([
      api.getProfile(token),
      api.getCart(token),
      api.listOrders(token),
      api.listChatSessions(token),
      api.getChatMemory(token),
    ])
      .then(([prof, c, ord, sess, mem]) => {
        if (!alive) return;
        setProfile(prof);
        setCart(c);
        setOrders(ord.orders);
        setSessions(sess);
        setMemory(mem);
      })
      .catch(() => {
        if (!alive) return;
        localStorage.removeItem(TOKEN_KEY);
        setToken(null);
        setProfile(null);
      })
      .finally(() => {
        if (alive) setBooting(false);
      });
    return () => {
      alive = false;
    };
  }, [token]);

  const handleAuthenticated = (auth: AuthResponse) => {
    localStorage.setItem(TOKEN_KEY, auth.access_token);
    setToken(auth.access_token);
    setProfile(auth.profile);
    setSessions([]);
    setActiveSessionId(null);
    setMessages([]);
  };

  const handleLogout = () => {
    streamAbortRef.current?.abort();
    localStorage.removeItem(TOKEN_KEY);
    setToken(null);
    setProfile(null);
    setCart(null);
    setOrders([]);
    setSessions([]);
    setActiveSessionId(null);
    setMessages([]);
    setMemory(null);
  };

  const handleSelectSession = async (sessionId: string) => {
    if (!token) return;
    setMobileLeftOpen(false);
    try {
      const detail = await api.getChatSession(token, sessionId);
      setActiveSessionId(detail.id);
      setMessages(detail.messages);
    } catch (err) {
      showToast('error', err instanceof Error ? err.message : 'Failed to load chat session.');
    }
  };

  const handleNewChat = () => {
    streamAbortRef.current?.abort();
    setActiveSessionId(null);
    setMessages([]);
    setMobileLeftOpen(false);
  };

  const handleDeleteSession = async (sessionId: string, e: React.MouseEvent) => {
    e.stopPropagation();
    if (!token) return;
    try {
      await api.deleteChatSession(token, sessionId);
      setSessions((prev) => prev.filter((s) => s.id !== sessionId));
      if (activeSessionId === sessionId) {
        setActiveSessionId(null);
        setMessages([]);
      }
    } catch {
      showToast('error', 'Could not delete chat session.');
    }
  };

  const handleSendMessage = async (text: string) => {
    if (!token || sending) return;
    const userMsg: ChatMessage = {
      id: `user-${Date.now()}`,
      role: 'user',
      content: text,
      tool_calls: [],
      created_at: new Date().toISOString(),
    };
    const tempAssistantId = `asst-${Date.now()}`;
    const placeholder: ChatMessage = {
      id: tempAssistantId,
      role: 'assistant',
      content: '',
      tool_calls: [],
      guardrail_flags: [],
      created_at: new Date().toISOString(),
      streaming: true,
      statusText: 'Connecting to /mcp...',
    };

    setMessages((prev) => [...prev, userMsg, placeholder]);
    setSending(true);
    const controller = new AbortController();
    streamAbortRef.current = controller;

    let resolvedSessionId = activeSessionId;

    try {
      await api.streamChatTurn(
        token,
        { message: text, session_id: resolvedSessionId },
        (eventName, data) => {
          if (eventName === 'session') {
            const sid = String(data.session_id ?? '');
            if (sid) {
              resolvedSessionId = sid;
              setActiveSessionId(sid);
            }
          } else if (eventName === 'status') {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId ? { ...m, statusText: String(data.message ?? 'Thinking...') } : m,
              ),
            );
          } else if (eventName === 'tool_start') {
            const tname = String(data.tool_name ?? 'tool');
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId
                  ? { ...m, statusText: `Calling MCP tool: ${tname}...` }
                  : m,
              ),
            );
          } else if (eventName === 'tool_end') {
            const trace = data as unknown as ToolCallTrace;
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId
                  ? { ...m, tool_calls: [...m.tool_calls, trace] }
                  : m,
              ),
            );
            // Auto-sync live Cart & Orders immediately after MCP mutating/preview tools!
            if (shouldSyncCart(trace.tool_name)) {
              refreshCart(token);
            }
            if (trace.tool_name === 'place_order' || trace.tool_name === 'cancel_order') {
              refreshOrders(token);
            }
          } else if (eventName === 'guardrail') {
            const newFlags = Array.isArray(data.flags) ? (data.flags as string[]) : [];
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId
                  ? {
                      ...m,
                      guardrail_flags: Array.from(new Set([...(m.guardrail_flags ?? []), ...newFlags])),
                    }
                  : m,
              ),
            );
          } else if (eventName === 'token') {
            const chunk = String(data.text ?? '');
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId ? { ...m, content: m.content + chunk } : m,
              ),
            );
          } else if (eventName === 'done') {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId
                  ? {
                      ...m,
                      content: String(data.reply ?? m.content),
                      tool_calls: Array.isArray(data.tool_calls)
                        ? (data.tool_calls as ToolCallTrace[])
                        : m.tool_calls,
                      guardrail_flags: Array.isArray(data.guardrail_flags)
                        ? (data.guardrail_flags as string[])
                        : m.guardrail_flags,
                      latency_ms: typeof data.latency_ms === 'number' ? data.latency_ms : undefined,
                      model: typeof data.model === 'string' ? data.model : undefined,
                      memory_used: Boolean(data.memory_used),
                      streaming: false,
                      statusText: undefined,
                    }
                  : m,
              ),
            );
            refreshSessionsAndMemory(token);
            refreshCart(token);
            refreshOrders(token);
          } else if (eventName === 'error') {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId
                  ? {
                      ...m,
                      content: `⚠ ${String(data.message ?? 'Genie encountered an error.')}`,
                      streaming: false,
                      statusText: undefined,
                    }
                  : m,
              ),
            );
          }
        },
        controller.signal,
      );
    } catch (err) {
      if (!controller.signal.aborted) {
        const msg = err instanceof Error ? err.message : 'Unable to reach Genie chat stream.';
        setMessages((prev) =>
          prev.map((m) =>
            m.id === tempAssistantId
              ? { ...m, content: `⚠ ${msg}`, streaming: false, statusText: undefined }
              : m,
          ),
        );
      }
    } finally {
      setSending(false);
      streamAbortRef.current = null;
    }
  };

  const handleAddDish = async (dish: Dish) => {
    if (!token) return;
    try {
      const updated = await api.addCartItem(token, dish.dish_id, 1, 'add');
      setCart(updated);
      setRightTab('cart');
      showToast('success', `Added ${dish.name} [${dish.dish_id}] · ₹${dish.price}`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Could not add item.';
      showToast('error', msg);
    }
  };

  const handleOrderPlaced = (order: Order) => {
    setOrders((prev) => [order, ...prev.filter((o) => o.id !== order.id)]);
    refreshCart(token!);
    refreshSessionsAndMemory(token!);
    // Inject live order tracking card right into the active chat stream (G3)!
    setMessages((prev) => [
      ...prev,
      {
        id: `track-${order.id}-${Date.now()}`,
        role: 'assistant',
        content: `Your order from **${order.restaurant_name}** (**₹${order.total_amount}**) is confirmed! Streaming live status updates below:`,
        tool_calls: [],
        created_at: new Date().toISOString(),
        trackedOrderIds: [order.id],
      },
    ]);
  };

  const handleOrderUpdated = useCallback((updated: Order) => {
    setOrders((prev) => prev.map((o) => (o.id === updated.id ? updated : o)));
  }, []);

  if (booting) {
    return (
      <div className="auth-page">
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, color: 'var(--text-muted)' }}>
          <Flame size={22} color="var(--accent)" /> Loading Twiggy Genie...
        </div>
      </div>
    );
  }

  if (!token || !profile) {
    return <AuthScreen onAuthenticated={handleAuthenticated} />;
  }

  const cartCount = cart?.item_count ?? 0;

  return (
    <div className="app-shell">
      {/* Top Bar */}
      <header className="topbar">
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <button
            type="button"
            className="btn btn-ghost btn-icon mobile-only"
            onClick={() => setMobileLeftOpen((v) => !v)}
            title="Chats"
          >
            <Menu size={18} />
          </button>
          <div className="brand">
            <div className="brand-icon">
              {lateNightMode ? <Moon size={18} /> : <Flame size={18} />}
            </div>
            <div>
              <div className="brand-title">Twiggy Genie</div>
              <div className="brand-sub">
                <ShieldCheck size={11} color="var(--emerald)" />
                Safe AI via <span className="mono">/mcp</span>
              </div>
            </div>
          </div>
        </div>

        <div className="topbar-actions">
          <button
            type="button"
            className={`btn btn-sm btn-late-night ${lateNightMode ? 'active' : ''}`}
            onClick={() => {
              setLateNightMode((v) => !v);
              setShowLateNight(true);
            }}
            title="Toggle Late-Night Mode (12 kitchens open 18:00-02:00 IST)"
          >
            <Moon size={13} />
            Late-Night
          </button>

          <button
            type="button"
            className="btn btn-sm"
            onClick={() => setShowProfile(true)}
            title="Edit diet, allergens, budget & smart location"
          >
            <MapPin size={13} color="var(--accent)" />
            {profile.city} · <span style={{ textTransform: 'capitalize' }}>{profile.diet}</span>
            {profile.allergens.length > 0 ? ` · ${profile.allergens.length} blocked` : ''}
          </button>

          <button
            type="button"
            className="btn btn-sm mobile-only"
            onClick={() => setMobileRightOpen((v) => !v)}
          >
            <ShoppingBag size={13} /> {cartCount}
          </button>

          <button type="button" className="btn btn-ghost btn-icon" onClick={handleLogout} title="Log out">
            <LogOut size={16} />
          </button>
        </div>
      </header>

      {/* Main 3-Pane Workspace */}
      <div className="workspace">
        {/* Left Sidebar: Chat Sessions & Profile Summary */}
        <aside className={`sidebar-left ${mobileLeftOpen ? 'mobile-open' : ''}`}>
          <button
            type="button"
            className="btn btn-primary"
            style={{ width: '100%' }}
            onClick={handleNewChat}
          >
            <MessageSquarePlus size={15} /> New Chat
          </button>

          <div className="session-list">
            {sessions.length === 0 ? (
              <div style={{ fontSize: 12, color: 'var(--text-dim)', padding: '10px 6px' }}>
                Your conversations will appear here.
              </div>
            ) : (
              sessions.map((s) => (
                <div
                  key={s.id}
                  className={`session-item ${activeSessionId === s.id ? 'active' : ''}`}
                  onClick={() => handleSelectSession(s.id)}
                  role="button"
                  tabIndex={0}
                >
                  <span className="session-item-title">{s.title}</span>
                  <button
                    type="button"
                    className="btn btn-ghost btn-icon"
                    style={{ padding: 3 }}
                    onClick={(e) => handleDeleteSession(s.id, e)}
                    title="Delete chat"
                  >
                    <Trash2 size={12} />
                  </button>
                </div>
              ))
            )}
          </div>

          {memory && memory.past_order_count > 0 && (
            <div className="memory-card">
              <div style={{ display: 'flex', alignItems: 'center', gap: 5, fontWeight: 700, color: '#6ee7b7' }}>
                <Sparkles size={12} /> G2 Order Memory
              </div>
              <div>{memory.past_order_count} past order(s) remembered</div>
              {memory.favorite_restaurants[0] && (
                <div style={{ color: 'var(--text)' }}>
                  Top: {memory.favorite_restaurants[0].name}
                </div>
              )}
            </div>
          )}

          <div className="profile-mini">
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <strong style={{ fontSize: 12.5 }}>{profile.full_name || 'Your Profile'}</strong>
              <button
                type="button"
                className="btn btn-ghost btn-icon"
                style={{ padding: 3 }}
                onClick={() => setShowProfile(true)}
                title="Edit profile"
              >
                <UserCog size={14} />
              </button>
            </div>
            <div style={{ color: 'var(--text-muted)', fontSize: 11.5 }}>
              {profile.address_text || `${profile.city} Center`}
            </div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
              <span className="pill pill-emerald" style={{ fontSize: 10 }}>{profile.diet}</span>
              {profile.default_budget && (
                <span className="pill" style={{ fontSize: 10 }}>≤ ₹{profile.default_budget}</span>
              )}
              {profile.allergens.map((a) => (
                <span key={a} className="pill pill-rose" style={{ fontSize: 10 }}>no {a}</span>
              ))}
            </div>
          </div>
        </aside>

        {/* Center: Streaming Chat Panel */}
        <ChatPanel
          token={token}
          profile={profile}
          messages={messages}
          sending={sending}
          lateNightMode={lateNightMode}
          memory={memory}
          onSend={handleSendMessage}
          onStop={() => streamAbortRef.current?.abort()}
          onAddDish={handleAddDish}
          onOrderUpdated={handleOrderUpdated}
        />

        {/* Right Sidebar: Live Cart & Orders */}
        <aside className={`sidebar-right ${mobileRightOpen ? 'mobile-open' : ''}`}>
          <CartPanel
            token={token}
            cart={cart}
            orders={orders}
            activeTab={rightTab}
            onTabChange={setRightTab}
            onCartChanged={setCart}
            onRefreshCart={() => refreshCart(token)}
            onOrderPlaced={handleOrderPlaced}
            onOrderUpdated={handleOrderUpdated}
            onToast={showToast}
          />
        </aside>
      </div>

      {/* Modals & Drawers */}
      {showProfile && (
        <ProfileModal
          token={token}
          profile={profile}
          onClose={() => setShowProfile(false)}
          onSaved={(updated) => {
            setProfile(updated);
            refreshCart(token);
            showToast('success', `Profile saved via PATCH /api/profile (${updated.city}, ${updated.diet}).`);
          }}
        />
      )}

      {showLateNight && (
        <LateNightDrawer
          token={token}
          userCity={profile.city}
          onClose={() => setShowLateNight(false)}
          onAddDish={handleAddDish}
          onAskGenie={(prompt) => handleSendMessage(prompt)}
        />
      )}

      {toast && <div className={`toast ${toast.tone}`}>{toast.text}</div>}
    </div>
  );
};

export default App;
