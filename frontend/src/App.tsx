import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Bell,
  CloudRain,
  Leaf,
  LogOut,
  MapPin,
  MessageSquare,
  MessageSquarePlus,
  Moon,
  Package,
  ShieldAlert,
  ShoppingBag,
  SlidersHorizontal,
  Store,
  Trash2,
  User as UserIcon,
  Users,
  Wallet,
} from 'lucide-react';
import * as api from './api/client';
import { AuthScreen } from './components/AuthScreen';
import { CartPanel } from './components/CartPanel';
import { ChatPanel } from './components/ChatPanel';
import { ChristmasCelebrationBg } from './components/ChristmasCelebrationBg';
import { FloatingFoodBg } from './components/FloatingFoodBg';
import { GenieMascot } from './components/GenieMascot';
import { GroupOrderModal } from './components/GroupOrderModal';
import { LateNightDrawer } from './components/LateNightDrawer';
import { ProfileModal } from './components/ProfileModal';
import { RestaurantsBrowser } from './components/RestaurantsBrowser';
import { WeatherSuggestionsDrawer } from './components/WeatherSuggestionsDrawer';
import type {
  AuthResponse,
  ChatMemory,
  ChatMessage,
  ChatSessionSummary,
  Dish,
  MultiCart,
  Order,
  ToolCallTrace,
  UserProfile,
  WeatherSuggestionsResponse,
} from './types';
import { shouldSyncCart } from './utils/guardrails';

const TOKEN_KEY = 'twiggy_genie_jwt';
const EMAIL_KEY = 'twiggy_genie_email';
const XMAS_THEME_KEY = 'twiggy_christmas_night';

type CenterView = 'chat' | 'restaurants';

export const App: React.FC = () => {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem(TOKEN_KEY));
  const [userEmail, setUserEmail] = useState<string | null>(() => localStorage.getItem(EMAIL_KEY));
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [booting, setBooting] = useState<boolean>(() => Boolean(localStorage.getItem(TOKEN_KEY)));

  const [centerView, setCenterView] = useState<CenterView>('chat');
  const [menuRestaurantId, setMenuRestaurantId] = useState<string | null>(null);

  const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [memory, setMemory] = useState<ChatMemory | null>(null);
  const [sending, setSending] = useState(false);

  const [multiCart, setMultiCart] = useState<MultiCart | null>(null);
  const [splitMode, setSplitMode] = useState(false);
  const [orders, setOrders] = useState<Order[]>([]);
  const [rightTab, setRightTab] = useState<'cart' | 'orders'>('cart');

  const [weatherInfo, setWeatherInfo] = useState<WeatherSuggestionsResponse | null>(null);
  const [showProfile, setShowProfile] = useState(false);
  const [showLateNight, setShowLateNight] = useState(false);
  const [showWeather, setShowWeather] = useState(false);
  const [showGroupModal, setShowGroupModal] = useState(false);
  const [initialGroupCode, setInitialGroupCode] = useState<string | null>(() => {
    if (typeof window === 'undefined') return null;
    return new URLSearchParams(window.location.search).get('group');
  });
  const [lateNightMode, setLateNightMode] = useState(false);
  const [christmasNight, setChristmasNight] = useState<boolean>(
    () => typeof window !== 'undefined' && localStorage.getItem(XMAS_THEME_KEY) === '1',
  );
  const [xmasBurstKey, setXmasBurstKey] = useState(0);
  const [mobileLeftOpen, setMobileLeftOpen] = useState(false);
  const [mobileRightOpen, setMobileRightOpen] = useState(false);

  const [toast, setToast] = useState<{ tone: 'success' | 'error'; text: string } | null>(null);
  const streamAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (initialGroupCode && token && profile) {
      setShowGroupModal(true);
    }
  }, [initialGroupCode, token, profile]);

  const showToast = useCallback((tone: 'success' | 'error', text: string) => {
    setToast({ tone, text });
    window.setTimeout(() => {
      setToast((prev) => (prev?.text === text ? null : prev));
    }, 3600);
  }, []);

  useEffect(() => {
    document.body.classList.toggle('late-night-theme', lateNightMode);
    return () => {
      document.body.classList.remove('late-night-theme');
    };
  }, [lateNightMode]);

  useEffect(() => {
    document.body.classList.toggle('christmas-night-theme', christmasNight);
    if (typeof window !== 'undefined') {
      localStorage.setItem(XMAS_THEME_KEY, christmasNight ? '1' : '0');
    }
    return () => {
      document.body.classList.remove('christmas-night-theme');
    };
  }, [christmasNight]);

  const toggleChristmasNight = useCallback(() => {
    setChristmasNight((prev) => {
      const next = !prev;
      if (next) {
        setXmasBurstKey((k) => k + 1);
        showToast('success', '🎄 Merry Christmas! Festive Night theme activated.');
      }
      return next;
    });
  }, [showToast]);

  const refreshCart = useCallback(async (tok: string) => {
    try {
      const c = await api.getAllCarts(tok);
      setMultiCart(c);
      if (c.restaurant_count > 1) setSplitMode(true);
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
      api.getAllCarts(token),
      api.listOrders(token),
      api.listChatSessions(token),
      api.getChatMemory(token),
      api.getWeatherSuggestions(token, 'auto').catch(() => null),
    ])
      .then(([prof, c, ord, sess, mem, weather]) => {
        if (!alive) return;
        setProfile(prof);
        setMultiCart(c);
        if (c.restaurant_count > 1) setSplitMode(true);
        setOrders(ord.orders);
        setSessions(sess);
        setMemory(mem);
        setWeatherInfo(weather);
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
    if (auth.email) {
      localStorage.setItem(EMAIL_KEY, auth.email);
      setUserEmail(auth.email);
    }
    setToken(auth.access_token);
    setProfile(auth.profile);
    setSessions([]);
    setActiveSessionId(null);
    setMessages([]);
    setCenterView('chat');
  };

  const handleLogout = () => {
    streamAbortRef.current?.abort();
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(EMAIL_KEY);
    setToken(null);
    setUserEmail(null);
    setProfile(null);
    setShowProfile(false);
    setMultiCart(null);
    setSplitMode(false);
    setOrders([]);
    setSessions([]);
    setActiveSessionId(null);
    setMessages([]);
    setMemory(null);
    setWeatherInfo(null);
  };

  const handleSelectSession = async (sessionId: string) => {
    if (!token) return;
    setMobileLeftOpen(false);
    setCenterView('chat');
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
    setCenterView('chat');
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
    setCenterView('chat');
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
      statusText: 'Checking restaurants & safety guardrails...',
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
                m.id === tempAssistantId ? { ...m, statusText: 'Checking options...' } : m,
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
            if (shouldSyncCart(trace.tool_name)) refreshCart(token);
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
      await api.addCartItem(token, dish.dish_id, 1, 'add', splitMode);
      await refreshCart(token);
      setRightTab('cart');
      setMobileRightOpen(true);
      showToast('success', `Added ${dish.name} [${dish.dish_id}] · ₹${dish.price}`);
    } catch (err) {
      if (err instanceof api.ApiError && err.code === 'RESTAURANT_CONFLICT' && !splitMode) {
        const keepBoth = window.confirm(
          `${err.message}\n\nEnable Split Cart mode to keep both restaurants and place separate orders together?`,
        );
        if (keepBoth) {
          try {
            setSplitMode(true);
            await api.addCartItem(token, dish.dish_id, 1, 'add', true);
            await refreshCart(token);
            setRightTab('cart');
            showToast('success', `Split Cart enabled! Added ${dish.name} [${dish.dish_id}] · ₹${dish.price}`);
            return;
          } catch (retryErr) {
            showToast('error', retryErr instanceof Error ? retryErr.message : 'Could not add split item.');
            return;
          }
        }
      }
      showToast('error', err instanceof Error ? err.message : 'Could not add item.');
    }
  };

  const handleOrdersPlaced = (placedOrders: Order[], splitGroupId?: string | null) => {
    const newIds = new Set(placedOrders.map((o) => o.id));
    setOrders((prev) => [...placedOrders, ...prev.filter((o) => !newIds.has(o.id))]);
    refreshCart(token!);
    refreshSessionsAndMemory(token!);
    if (placedOrders.length === 1) {
      const order = placedOrders[0];
      setMessages((prev) => [
        ...prev,
        {
          id: `track-${order.id}-${Date.now()}`,
          role: 'assistant',
          content: `Your order from **${order.restaurant_name}** (**₹${order.total_amount}**) is confirmed! Tracking live updates below:`,
          tool_calls: [],
          created_at: new Date().toISOString(),
          trackedOrderIds: [order.id],
        },
      ]);
    } else if (placedOrders.length > 1) {
      const combined = placedOrders.reduce((s, o) => s + o.total_amount, 0);
      const groupLabel = splitGroupId ? ` (Group \`${splitGroupId.slice(0, 6)}\`)` : '';
      setMessages((prev) => [
        ...prev,
        {
          id: `track-split-${Date.now()}`,
          role: 'assistant',
          content: `Placed **${placedOrders.length} split orders** totaling **₹${combined}**${groupLabel}! Tracking all live below:`,
          tool_calls: [],
          created_at: new Date().toISOString(),
          trackedOrderIds: placedOrders.map((o) => o.id),
        },
      ]);
    }
  };

  const handleOrderUpdated = useCallback((updated: Order) => {
    setOrders((prev) => prev.map((o) => (o.id === updated.id ? updated : o)));
  }, []);

  const handleViewRestaurantMenu = (restaurantId: string) => {
    setMenuRestaurantId(restaurantId);
    setCenterView('restaurants');
    setMobileLeftOpen(false);
  };

  if (booting) {
    return (
      <div className="auth-page">
        {christmasNight ? (
          <ChristmasCelebrationBg variant="auth" />
        ) : (
          <FloatingFoodBg variant="auth" />
        )}
        <div
          style={{
            position: 'relative',
            zIndex: 1,
            display: 'flex',
            alignItems: 'center',
            gap: 12,
            fontWeight: 700,
            fontSize: 16,
          }}
        >
          <GenieMascot size={38} /> Loading Twiggy Genie...
        </div>
      </div>
    );
  }

  if (!token || !profile) {
    return (
      <AuthScreen
        onAuthenticated={handleAuthenticated}
        christmasNight={christmasNight}
        burstKey={xmasBurstKey}
        onToggleChristmasNight={toggleChristmasNight}
      />
    );
  }

  const cartCount = multiCart?.total_item_count ?? 0;
  const activeOrdersCount = orders.filter(
    (o) => o.status !== 'DELIVERED' && o.status !== 'CANCELLED',
  ).length;
  const displayName = profile.full_name || 'Foodie';
  const initial = displayName.trim().charAt(0).toUpperCase() || 'U';
  const shortAddress =
    profile.address_text && profile.address_text.includes(',')
      ? `${profile.city}, ${profile.address_text.split(',')[0].trim()}`
      : profile.city;

  return (
    <div className="app-shell">
      {christmasNight ? (
        <ChristmasCelebrationBg variant="app" burstKey={xmasBurstKey} />
      ) : (
        <FloatingFoodBg variant="app" />
      )}
      {/* LEFT SIDEBAR */}
      <aside className={`sidebar-left ${mobileLeftOpen ? 'mobile-open' : ''}`}>
        <div className="brand-lockup">
          <GenieMascot size={42} />
          <div>
            <div className="brand-title-row">
              Twiggy <span className="brand-genie-pill">Genie</span>
            </div>
            <div className="brand-sub">Food ordering assistant</div>
          </div>
        </div>

        <nav className="nav-list" aria-label="Main navigation">
          <button
            type="button"
            className={`nav-item ${centerView === 'chat' ? 'active' : ''}`}
            onClick={() => {
              setCenterView('chat');
              setMobileLeftOpen(false);
            }}
          >
            <MessageSquare size={17} /> Chat
          </button>

          <button
            type="button"
            className={`nav-item ${centerView === 'restaurants' ? 'active' : ''}`}
            onClick={() => {
              setCenterView('restaurants');
              setMobileLeftOpen(false);
            }}
          >
            <Store size={17} /> Restaurants
          </button>

          <button
            type="button"
            className={`nav-item ${rightTab === 'orders' && mobileRightOpen ? 'active' : ''}`}
            onClick={() => {
              setRightTab('orders');
              setMobileRightOpen(true);
              setMobileLeftOpen(false);
            }}
          >
            <Package size={17} /> Orders
            {(activeOrdersCount > 0 || orders.length > 0) && (
              <span className="nav-badge">{activeOrdersCount || orders.length}</span>
            )}
          </button>

          <button
            type="button"
            className="nav-item"
            onClick={() => {
              setShowProfile(true);
              setMobileLeftOpen(false);
            }}
          >
            <UserIcon size={17} /> My Profile
          </button>

          <button
            type="button"
            className="nav-item"
            onClick={() => {
              setShowProfile(true);
              setMobileLeftOpen(false);
            }}
          >
            <SlidersHorizontal size={17} /> Preferences
          </button>
        </nav>

        {/* Light Blue User Profile Card */}
        <div className="profile-card-blue">
          <div className="profile-card-head">
            <div className="avatar-circle">{initial}</div>
            <div style={{ minWidth: 0 }}>
              <div style={{ fontSize: 13.5, fontWeight: 800, color: 'var(--text)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {displayName}
              </div>
              <div style={{ fontSize: 12, color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: 3 }}>
                <MapPin size={12} /> {profile.city}
              </div>
            </div>
          </div>
          <div className="profile-card-rows">
            <div className="profile-card-row">
              <Leaf size={14} color="#16A34A" />
              <span>
                <strong>Diet:</strong>{' '}
                <span style={{ textTransform: 'capitalize' }}>{profile.diet}</span>
              </span>
            </div>
            <div className="profile-card-row">
              <ShieldAlert size={14} color="#DC2626" />
              <span>
                <strong>Allergens:</strong>{' '}
                {profile.allergens.length > 0 ? profile.allergens.join(', ') : 'None'}
              </span>
            </div>
            <div className="profile-card-row">
              <Wallet size={14} color="#D97706" />
              <span>
                <strong>Default Budget:</strong>{' '}
                {profile.default_budget ? `₹${profile.default_budget}` : 'Any'}
              </span>
            </div>
          </div>
        </div>

        {/* Recent Chats & Logout */}
        <div className="session-section">
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '0 4px' }}>
            <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
              Chats
            </span>
            <button type="button" className="btn btn-ghost btn-sm" style={{ padding: '2px 6px' }} onClick={handleNewChat} title="New chat">
              <MessageSquarePlus size={14} /> New
            </button>
          </div>
          <div className="session-list">
            {sessions.slice(0, 6).map((s) => (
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
                  style={{ padding: 2 }}
                  onClick={(e) => handleDeleteSession(s.id, e)}
                  title="Delete chat"
                >
                  <Trash2 size={11} />
                </button>
              </div>
            ))}
          </div>
          <button type="button" className="btn btn-sm" style={{ width: '100%' }} onClick={handleLogout}>
            <LogOut size={13} /> Log out
          </button>
        </div>
      </aside>

      {/* CENTER COLUMN */}
      <main className="center-column">
        <div className="center-topbar">
          <button
            type="button"
            className="top-icon-btn mobile-only"
            onClick={() => setMobileLeftOpen((v) => !v)}
            aria-label="Toggle menu"
          >
            <GenieMascot size={22} />
          </button>

          <div className="topbar-pills">
            <button
              type="button"
              className={`top-pill xmas-toggle-pill ${christmasNight ? 'active' : ''}`}
              onClick={toggleChristmasNight}
              title={christmasNight ? 'Switch to light theme' : 'Switch to Christmas Night theme'}
            >
              {christmasNight ? '☀️ Light' : '🎄 Xmas'}
            </button>

            <button
              type="button"
              className="top-pill"
              onClick={() => setShowProfile(true)}
              title="Change location, diet, allergens & budget"
            >
              <MapPin size={13} color="#D97706" /> {shortAddress}
            </button>

            <button
              type="button"
              className="top-pill blue"
              onClick={() => setShowWeather(true)}
              title="Weather-based safe food picks"
            >
              <CloudRain size={13} color="#0284C7" />
              {weatherInfo ? `${weatherInfo.temp_c}°C ${weatherInfo.label.split(' ')[0]}` : 'Weather'}
            </button>

            <button
              type="button"
              className="top-icon-btn"
              onClick={() => setShowGroupModal(true)}
              title="Shared Group Order Link"
            >
              <Users size={15} />
            </button>

            <button
              type="button"
              className="top-icon-btn"
              onClick={() => {
                setLateNightMode((v) => !v);
                setShowLateNight(true);
              }}
              title="Late-Night Mode & Demo IST Clock"
            >
              <Moon size={15} />
            </button>

            <button
              type="button"
              className="top-icon-btn"
              onClick={() => {
                setRightTab('orders');
                setMobileRightOpen(true);
              }}
              title="Live Orders"
            >
              <Bell size={15} />
              {activeOrdersCount > 0 && (
                <span
                  style={{
                    position: 'absolute',
                    top: 5,
                    right: 6,
                    width: 7,
                    height: 7,
                    borderRadius: 99,
                    background: '#EF4444',
                  }}
                />
              )}
            </button>

            <button
              type="button"
              className="avatar-circle sm"
              style={{ border: 'none' }}
              onClick={() => setShowProfile(true)}
              title="Profile"
            >
              {initial}
            </button>
          </div>
        </div>

        {centerView === 'restaurants' ? (
          <RestaurantsBrowser
            token={token}
            city={profile.city}
            initialRestaurantId={menuRestaurantId}
            onAddDish={handleAddDish}
            onClearInitial={() => setMenuRestaurantId(null)}
          />
        ) : (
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
            onViewMenu={handleViewRestaurantMenu}
          />
        )}
      </main>

      {/* RIGHT SIDEBAR — Cart & Live Order Tracking */}
      <aside className={`sidebar-right ${mobileRightOpen ? 'mobile-open' : ''}`}>
        <CartPanel
          token={token}
          multiCart={multiCart}
          splitMode={splitMode}
          onSplitModeChange={setSplitMode}
          orders={orders}
          activeTab={rightTab}
          onTabChange={setRightTab}
          onRefreshCart={() => refreshCart(token)}
          onOrdersPlaced={handleOrdersPlaced}
          onOrderUpdated={handleOrderUpdated}
          onToast={showToast}
        />
      </aside>

      {/* Mobile Bottom Navigation */}
      <nav className="mobile-bottom-nav" aria-label="Mobile navigation">
        <button
          type="button"
          className={`mobile-bnav-btn ${centerView === 'chat' && !mobileRightOpen ? 'active' : ''}`}
          onClick={() => {
            setCenterView('chat');
            setMobileRightOpen(false);
            setMobileLeftOpen(false);
          }}
        >
          <MessageSquare size={18} /> Chat
        </button>
        <button
          type="button"
          className={`mobile-bnav-btn ${centerView === 'restaurants' && !mobileRightOpen ? 'active' : ''}`}
          onClick={() => {
            setCenterView('restaurants');
            setMobileRightOpen(false);
            setMobileLeftOpen(false);
          }}
        >
          <Store size={18} /> Places
        </button>
        <button
          type="button"
          className={`mobile-bnav-btn ${mobileRightOpen && rightTab === 'cart' ? 'active' : ''}`}
          onClick={() => {
            setRightTab('cart');
            setMobileRightOpen(true);
            setMobileLeftOpen(false);
          }}
        >
          <ShoppingBag size={18} /> Cart {cartCount > 0 ? `(${cartCount})` : ''}
        </button>
        <button
          type="button"
          className={`mobile-bnav-btn ${mobileRightOpen && rightTab === 'orders' ? 'active' : ''}`}
          onClick={() => {
            setRightTab('orders');
            setMobileRightOpen(true);
            setMobileLeftOpen(false);
          }}
        >
          <Package size={18} /> Orders
        </button>
        <button
          type="button"
          className="mobile-bnav-btn"
          onClick={() => {
            setShowProfile(true);
            setMobileRightOpen(false);
            setMobileLeftOpen(false);
          }}
        >
          <UserIcon size={18} /> Profile
        </button>
      </nav>

      {/* Modals & Drawers */}
      {showProfile && (
        <ProfileModal
          token={token}
          profile={profile}
          email={userEmail}
          onClose={() => setShowProfile(false)}
          onLogout={handleLogout}
          onSaved={(updated) => {
            setProfile(updated);
            refreshCart(token);
            api
              .getWeatherSuggestions(token, 'auto', updated.city)
              .then(setWeatherInfo)
              .catch(() => {});
            showToast('success', `Profile saved (${updated.city}, ${updated.diet}).`);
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

      {showWeather && (
        <WeatherSuggestionsDrawer
          token={token}
          userCity={profile.city}
          onClose={() => setShowWeather(false)}
          onAddDish={handleAddDish}
          onAskGenie={(prompt) => handleSendMessage(prompt)}
        />
      )}

      {showGroupModal && (
        <GroupOrderModal
          token={token}
          userCity={profile.city}
          initialCode={initialGroupCode}
          onClose={() => {
            setShowGroupModal(false);
            setInitialGroupCode(null);
          }}
          onGroupCheckedOut={(orderId) => {
            refreshOrders(token);
            setRightTab('orders');
            setShowGroupModal(false);
            setInitialGroupCode(null);
            setMessages((prev) => [
              ...prev,
              {
                id: `track-grp-${orderId}-${Date.now()}`,
                role: 'assistant',
                content: 'Group order checked out! Streaming live status updates below:',
                tool_calls: [],
                created_at: new Date().toISOString(),
                trackedOrderIds: [orderId],
              },
            ]);
          }}
          onToast={showToast}
        />
      )}

      {toast && <div className={`toast ${toast.tone}`}>{toast.text}</div>}
    </div>
  );
};

export default App;
